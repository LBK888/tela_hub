"""Cancellation, artifact migration and durable cleanup regressions."""
import hashlib
import io
import os
import shlex
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

import test_tela_hub as fixture
from tela_hub import agent
from tela_hub.artifacts import result_path, migrate_results
from tela_hub.dispatch import Dispatcher
from tela_hub.service import Service
from tela_hub.transport import Transport, BUNDLE


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.HubTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.h=self.f.h

    def manifest(self,raw=b'committed video'):
        return {'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}

    def completed(self):
        b=self.f.plan();self.h.enqueue(b['id']);j=self.h.claim('local')
        self.h.update_job(j['id'],'succeeded',{'status':'succeeded','files':{}});self.h.claim('local')
        return b,j

    def test_flat_archive_migration_is_idempotent_and_conflicts_preserve_both(self):
        key='a'*32;folder=self.h.data/'results'/key;folder.mkdir()
        (folder/'output.mp4').write_bytes(b'video');(folder/'comparison.mp4').write_bytes(b'compare')
        migrate_results(self.h.data);migrate_results(self.h.data)
        self.assertEqual(b'video',result_path(self.h.data,key,'output.mp4').read_bytes())
        self.assertEqual(key+'_compare.mp4',result_path(self.h.data,key,'comparison.mp4').name)
        folder.mkdir();(folder/'output.mp4').write_bytes(b'different')
        with self.assertRaises(ValueError):result_path(self.h.data,key,'output.mp4')
        self.assertEqual(b'video',(self.h.data/'results'/(key+'.mp4')).read_bytes())
        self.assertEqual(b'different',(folder/'output.mp4').read_bytes())
        with self.assertRaises(ValueError):result_path(self.h.data,'../escape','output.mp4')

    def test_delete_half_finished_group_retains_completed_pair(self):
        other=self.f.add_asset('ref_pics','other.png','f'*64+'.png')
        b=self.f.plan(images=[self.f.image,other]);self.h.enqueue(b['id']);first=self.h.claim('local')
        self.h.update_job(first['id'],'succeeded',{'files':{'output.mp4':self.manifest()}})
        second=self.h.claim('local');self.h.cancel(b['id'],delete=True)
        self.assertEqual('cancelling',self.h.job(second['id'])['status'])
        self.h.update_job(second['id'],'cancelled');self.h.claim('local')
        self.assertEqual('cancelled',self.h.batches()[0]['status'])
        self.assertEqual('succeeded',self.h.batch(b['id'])['jobs'][0]['status'])
        self.assertIsNone(self.h.claim('local'))

    def test_stopping_a_group_with_an_earlier_failure_shows_interrupted(self):
        other=self.f.add_asset('ref_pics','other.png','f'*64+'.png')
        b=self.f.plan(images=[self.f.image,other]);self.h.enqueue(b['id']);first=self.h.claim('local')
        self.h.update_job(first['id'],'failed',error='Earlier render failed')
        second=self.h.claim('local');self.h.cancel(b['id'],delete=True)
        self.h.update_job(second['id'],'cancelled');self.h.claim('local')
        self.assertEqual('cancelled',self.h.batch(b['id'])['status'])
        self.assertEqual('failed',self.h.job(first['id'])['status'])

    def test_cancelled_comparison_collects_committed_main_video(self):
        b=self.f.plan();self.h.enqueue(b['id']);j=self.h.claim('local')
        self.h.cancel(b['id'],True)
        snapshot={'status':'cancelled','files':{'output.mp4':self.manifest()},'log':''}
        with patch('tela_hub.dispatch.Transport') as factory:
            factory.return_value.rpc.return_value=snapshot
            Dispatcher(self.h).tick(self.h.job(j['id']))
            factory.return_value.download.assert_called_once_with(j['id'],'output.mp4',self.manifest())
        self.assertEqual('cancelled',self.h.job(j['id'])['status'])

    def test_cleanup_offline_retries_and_preserves_flat_final(self):
        b,j=self.completed();raw=b'committed video';meta=self.manifest(raw)
        result_path(self.h.data,j['id'],'output.mp4').write_bytes(raw)
        self.h.update_job(j['id'],'succeeded',{'status':'succeeded','files':{'output.mp4':meta}})
        log=self.h.data/'logs'/(j['id']+'.log');log.write_text('saved log')
        result=Service(self.h).call('batches.clear_completed');self.assertEqual(1,result['requested'])
        with patch('tela_hub.dispatch.Transport') as factory:
            factory.return_value.rpc.side_effect=RuntimeError('offline')
            Dispatcher(self.h).clear_pending('local')
        self.assertTrue(log.exists());self.assertEqual('pending',self.h.batches()[0]['cleanup']['status'])
        with self.assertRaises(ValueError):self.h.retry(j['id'])
        with patch('tela_hub.dispatch.Transport') as factory:
            factory.return_value.rpc.return_value={'status':'missing'}
            Dispatcher(self.h).clear_pending('local')
            self.assertFalse(any(c.args[0]['action']=='launch' for c in factory.return_value.rpc.call_args_list))
        self.assertFalse(log.exists());self.assertEqual([],self.h.batches())
        self.assertEqual(raw,result_path(self.h.data,j['id'],'output.mp4').read_bytes())
        self.assertEqual(0,self.h.clear_completed()['requested'])

    def test_active_cleanup_refused_and_remote_ownership_guard(self):
        b=self.f.plan();self.h.enqueue(b['id']);self.h.claim('local')
        self.assertEqual(0,self.h.clear_completed()['requested'])
        base=self.h.data/'remote';folder=base/'jobs'/'owned';folder.mkdir(parents=True)
        agent.atomic(folder/'status.json',{'status':'cancelled','pid':os.getpid(),'pid_stamp':agent.process_stamp(os.getpid())})
        with self.assertRaises(ValueError):agent.rpc(base,{'action':'cleanup','id':'owned','files':{}})
        self.assertTrue(folder.exists())
        agent.atomic(folder/'status.json',{'status':'cancelled'})
        (folder/'run.log').write_text('intermediate');agent.rpc(base,{'action':'cleanup','id':'owned','files':{}})
        self.assertFalse(folder.exists())
        agent.rpc(base,{'action':'cleanup','id':'owned','files':{}})
        with self.assertRaises(ValueError):agent.rpc(base,{'action':'launch','id':'owned','config':{}})

    def test_old_cancelled_worker_recovers_only_committed_outputs(self):
        base=self.h.data/'remote';folder=base/'jobs'/'old';folder.mkdir(parents=True)
        raw=b'committed video';(folder/'output.mp4').write_bytes(raw)
        agent.atomic(folder/'status.json',{'status':'cancelled','files':{}})
        agent.atomic(folder/'config.json',{'adapter':'native','kind':'reference_video','output_ext':'mp4'})
        agent.atomic(folder/'native-state.json',{'sha256':self.manifest(raw)['sha256']})
        snapshot=agent.rpc(base,{'action':'snapshot','id':'old'})
        self.assertEqual({'output.mp4':self.manifest(raw)},snapshot['files'])
        with self.assertRaises(ValueError):agent.rpc(base,{'action':'cleanup','id':'old','files':{}})
        (folder/'output.mp4').write_bytes(b'changed')
        self.assertEqual({},agent.rpc(base,{'action':'snapshot','id':'old'})['files'])
        with self.assertRaises(ValueError):agent.rpc(base,{'action':'cleanup','id':'old','files':{}})
        self.assertTrue((folder/'output.mp4').exists())

    def test_cleanup_refuses_changed_remote_manifest_without_overwriting_archive(self):
        b,j=self.completed();raw=b'committed video';meta=self.manifest(raw)
        result_path(self.h.data,j['id'],'output.mp4').write_bytes(raw)
        self.h.update_job(j['id'],'succeeded',{'files':{'output.mp4':meta}});self.h.clear_completed()
        with patch('tela_hub.dispatch.Transport') as factory:
            factory.return_value.rpc.return_value={'status':'succeeded','files':{'output.mp4':self.manifest(b'changed')}}
            Dispatcher(self.h).clear_pending('local')
            factory.return_value.download.assert_not_called()
        self.assertEqual(raw,result_path(self.h.data,j['id'],'output.mp4').read_bytes())
        self.assertIn('changed',self.h.batches()[0]['cleanup']['error'])

    def test_bulk_clear_keeps_interrupted_workspaces(self):
        b=self.f.plan();self.h.enqueue(b['id']);j=self.h.claim('local')
        self.h.cancel(b['id'],True);self.h.update_job(j['id'],'cancelled');self.h.claim('local')
        self.assertEqual(0,self.h.clear_completed()['requested'])
        self.assertEqual(b['id'],self.h.batches()[0]['id'])

    def test_cleanup_keeps_a_manually_edited_local_final(self):
        b,j=self.completed();meta=self.manifest()
        result_path(self.h.data,j['id'],'output.mp4').write_bytes(b'manually edited video')
        self.h.update_job(j['id'],'succeeded',{'files':{'output.mp4':meta}});self.h.clear_completed()
        with patch('tela_hub.dispatch.Transport') as factory:
            factory.return_value.rpc.return_value={'status':'succeeded','files':{'output.mp4':meta}}
            Dispatcher(self.h).clear_pending('local')
            factory.return_value.download.assert_not_called()
        self.assertEqual(b'manually edited video',result_path(self.h.data,j['id'],'output.mp4').read_bytes())
        self.assertIn('Local artifact changed',self.h.batches()[0]['cleanup']['error'])

    def test_worker_cancel_during_comparison_publishes_committed_main(self):
        from tela_hub import native_job
        base=self.h.data/'worker';folder=base/'jobs'/'cancelcomparison';folder.mkdir(parents=True)
        raw=b'committed video';(folder/'output.mp4').write_bytes(raw)
        agent.atomic(folder/'native-state.json',self.manifest(raw))
        config={'kind':'reference_video','adapter':'native','output_ext':'mp4','images':[],
                'machine':{'python':sys.executable,'wait_for_gpu':False},'source':{'blob':'unused.mp4'}}
        agent.atomic(folder/'config.json',config)
        with patch.object(agent.Path,'home',return_value=self.h.data/'fakehome'),patch.dict(sys.modules,{'native_job':native_job}),patch.object(agent,'comparison',side_effect=InterruptedError('Cancelled comparison')):
            agent.worker(base,'cancelcomparison')
        state=agent.read(folder/'status.json')
        self.assertEqual('cancelled',state['status'])
        self.assertEqual({'output.mp4':self.manifest(raw)},state['files'])

    def test_repeated_remote_deploy_does_not_rewrite_active_bundle_files(self):
        machine=dict(self.h.machine('local'),transport='ssh',address='user@host',root=str(self.h.data/'remote'))
        transport=Transport(machine,self.h.data)
        def run_remote(command,**kwargs):
            script=shlex.split(command[-1])[-1]
            with patch('sys.stdin',io.StringIO(kwargs['input'].decode())):
                exec(script,{})
        with patch('tela_hub.transport.subprocess.run',side_effect=run_remote):
            transport.deploy()
            folder=Path(machine['root'])/'.hub/bin'/transport.bundle
            for name in BUNDLE:os.utime(folder/name,ns=(1000000000,1000000000))
            transport.deploy()
        self.assertTrue(all((folder/name).stat().st_mtime_ns==1000000000 for name in BUNDLE))
        self.assertEqual([],list(folder.glob('*.tmp')))

    def test_cancelled_comparison_pending_file_can_be_cleaned(self):
        base=self.h.data/'remote';folder=base/'jobs'/'pendingcompare';folder.mkdir(parents=True)
        raw=b'committed video';(folder/'output.mp4').write_bytes(raw)
        files={'output.mp4':self.manifest(raw)}
        agent.atomic(folder/'status.json',{'status':'cancelled','files':files})
        def stop_comparison(command,**kwargs):
            Path(command[-1]).write_bytes(b'uncommitted comparison')
            raise InterruptedError('Stopped during comparison')
        with patch.object(agent.subprocess,'check_output',return_value=b'{"streams":[{"codec_type":"video","width":810,"height":1440}]}'),patch.object(agent.subprocess,'run',side_effect=stop_comparison):
            with self.assertRaises(InterruptedError):
                agent.comparison('source.mp4',folder/'output.mp4',folder/'comparison.mp4',folder/'run.log')
        self.assertFalse((folder/'comparison.mp4').exists())
        self.assertTrue((folder/'comparison.pending.mp4').exists())
        agent.rpc(base,{'action':'cleanup','id':'pendingcompare','files':files})
        self.assertFalse(folder.exists())


if __name__=='__main__':unittest.main()
