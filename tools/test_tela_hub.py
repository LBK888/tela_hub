"""Queue/agent/API regression tests; no GPU or model weights required."""
import base64
import concurrent.futures
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch, Mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from tela_hub.core import Hub, REPO, POSE_RULE
from tela_hub import agent
from tela_hub.dispatch import Dispatcher
from tela_hub.service import Service
from tela_hub.transport import Transport
from tela_hub.web import Server, Handler


class HubTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='tela-hub-test-')
        self.addCleanup(self.temp.cleanup)
        self.h = Hub(Path(self.temp.name) / 'db')
        self.h.bootstrap()
        # Existing queue tests simulate a provisioned VLM host without loading models.
        with self.h.db(True) as db:
            db.execute("UPDATE machines SET config=json_set(config,'$.vlm_enabled',json('true')),health=?", ('{"vlm_ready":true}',))
        self.image = self.add_asset('ref_pics', 'image.png', 'a'*64+'.png')
        self.character = self.add_asset('ref_char', 'char.png', 'b'*64+'.png')
        self.source = self.add_asset('ref_vids', 'video.mp4', 'c'*64+'.mp4')
        self.voice = self.add_asset('ref_voice', 'voice.wav', 'd'*64+'.wav')

    def add_asset(self, category, name, blob):
        key = str(time.time_ns())
        info = {'streams': [{'codec_type': 'video', 'width': 1080, 'height': 1920,
                             'sample_aspect_ratio': '1:1', 'duration': '21'},
                            {'codec_type': 'audio', 'duration': '21'}], 'format': {'duration': '21'}}
        with self.h.db(True) as db:
            db.execute('INSERT INTO assets(id,category,name,blob,info,description,scene,created) VALUES(?,?,?,?,?,?,?,?)',
                       (key, category, name, blob, json.dumps(info), 'An adult woman in a red coat.', 'A quiet street.', time.time()))
        return key

    def plan(self, **kwargs):
        return self.h.plan(dict({'kind': 'motion', 'machine': 'local', 'images': [self.image], 'sources': [self.source]}, **kwargs))

    def test_preview_allows_move_while_streaming(self):
        from tela_hub.web import open_media
        path = Path(self.temp.name) / 'preview.mp4'
        path.write_bytes(b'preview')
        with open_media(path) as stream:
            path.rename(path.with_name('moved.mp4'))
            self.assertEqual(b'preview', stream.read())

    def test_cartesian_seeds_and_pose_snapshot(self):
        images = [self.image, self.add_asset('ref_pics', 'new.png', 'e'*64+'.png')]
        sources = [self.source] + [self.add_asset('ref_vids', f'v{i}.mp4', str(i)*64+'.mp4') for i in range(4)]
        b = self.plan(images=images, sources=sources)
        self.assertEqual(10, len(b['jobs']))
        self.assertEqual(10, len({j['config']['seed'] for j in b['jobs']}))
        self.assertTrue(all(POSE_RULE in j['config']['prompt'] for j in b['jobs']))
        self.assertEqual('832x1440', b['jobs'][0]['config']['size'])
        self.assertEqual([j['config']['seed'] for j in b['jobs']], [j['config']['seed'] for j in Hub(self.h.data).batch(b['id'])['jobs']])

    def test_fixed_seed_and_aspect(self):
        b = self.plan(kind='swap', images=[self.character], seed=42)
        c = b['jobs'][0]['config']
        self.assertEqual(42, c['seed'])
        w, h = map(int, c['size'].split('x'))
        self.assertLessEqual(w*h, 1200000)
        self.assertAlmostEqual(9/16, int(c['final_size'].split('x')[0])/int(c['final_size'].split('x')[1]))

    def test_lip_and_vlm_cardinality(self):
        self.assertEqual('lip', self.plan(kind='lip', sources=[self.voice])['jobs'][0]['config']['kind'])
        b = self.plan(kind='character_prompt', images=[self.character], sources=[])
        self.assertEqual(1, len(b['jobs']))
        self.assertNotIn('seed', b['jobs'][0]['config'])

    def test_individual_prompt_cas_and_dispatched_immutability(self):
        b = self.plan(); j = b['jobs'][0]
        text = j['config']['prompt'] + '\nA precise addition.'
        self.h.job_edit(j['id'], 1, text, 99)
        with self.assertRaises(ValueError): self.h.job_edit(j['id'], 1, text)
        self.h.enqueue(b['id']); self.h.claim('local')
        with self.assertRaises(ValueError): self.h.job_edit(j['id'], 2, text)
        self.assertEqual(text, self.h.job(j['id'])['config']['prompt'])

    def test_asset_revision_preserves_manual_edit(self):
        self.h.asset_edit(self.image, 1, 'Manual description', 'Manual scene')
        conflicts = self.h.apply_prompts([dict(id=self.image, revision=1, description='VLM', scene='VLM')])
        self.assertEqual(1, len(conflicts))
        self.assertEqual('Manual description', self.h.asset(self.image)['description'])

    def test_claim_concurrency_and_sticky_group(self):
        b = self.plan(); other = self.plan()
        self.h.enqueue(b['id']); self.h.enqueue(other['id'])
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            jobs = list(pool.map(lambda _: Hub(self.h.data).claim('local'), range(2)))
        self.assertEqual(jobs[0]['id'], jobs[1]['id'])
        self.h.reorder([other['id'], b['id']])
        self.assertEqual(b['id'], self.h.claim('local')['batch'])
        with self.assertRaises(ValueError): self.h.enqueue(b['id'])

    def test_pause_cancel_tombstone_and_reopen(self):
        b = self.plan(); self.h.enqueue(b['id']); self.h.pause('local', True)
        self.assertIsNone(self.h.claim('local'))
        self.h.pause('local', False); j = self.h.claim('local')
        self.h.cancel(b['id'], True)
        self.assertEqual('cancelling', Hub(self.h.data).claim('local')['status'])
        self.assertEqual(b['id'], self.h.batches()[0]['id'])
        self.h.update_job(j['id'], 'cancelled'); self.h.claim('local')
        self.assertEqual('cancelled', self.h.batch(b['id'])['status'])

    def test_machine_config_cannot_change_active_queue(self):
        b = self.plan(); self.h.enqueue(b['id'])
        with self.assertRaises(ValueError): self.h.machine_save(self.h.machine('local'))

    def test_retry_dispatched_job_cannot_be_edited(self):
        b=self.plan();self.h.enqueue(b['id']);j=self.h.claim('local')
        self.h.update_job(j['id'],'failed')
        with patch('tela_hub.transport.Transport'):
            self.h.retry(j['id'])
        with self.assertRaises(ValueError):self.h.job_edit(j['id'],j['revision'],j['config']['prompt'],17)

    def test_orphan_child_blocks_launch_and_concurrent_launch_is_unique(self):
        base=Path(self.temp.name)/'agent';folder=base/'jobs/test';folder.mkdir(parents=True)
        config={'kind':'motion'}
        key=__import__('hashlib').sha256(json.dumps(config,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        agent.atomic(folder/'config.json',config)
        agent.atomic(folder/'status.json',dict(status='running',key=key,pid=999999999,
                     child_pid=os.getpid(),child_pid_stamp=agent.process_stamp(os.getpid()),updated=0))
        with patch.object(agent,'detached') as spawn:
            self.assertEqual('orphaned',agent.rpc(base,dict(action='launch',id='test',config=config))['status'])
            spawn.assert_not_called()
        def spawn(*args):time.sleep(.1);return Mock(pid=os.getpid())
        with patch.object(agent,'detached',side_effect=spawn) as launch:
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                list(pool.map(lambda _:agent.rpc(base,dict(action='launch',id='concurrent',config=config)),range(2)))
            self.assertEqual(1,launch.call_count)

    def test_network_loss_keeps_slot(self):
        b = self.plan(); self.h.enqueue(b['id']); j = self.h.claim('local')
        with patch('tela_hub.dispatch.Transport') as transport:
            transport.return_value.rpc.side_effect = TimeoutError('Connection lost')
            with self.assertRaises(TimeoutError): Dispatcher(self.h).tick(j)
        self.assertEqual(j['id'], self.h.claim('local')['id'])

    def test_log_offsets_and_vlm_receipt(self):
        b = self.plan(kind='motion_prompt'); self.h.enqueue(b['id']); j = self.h.claim('local')
        response = {'status':'succeeded', 'files':{}, 'log':base64.b64encode(b'hello\n').decode(),
                    'prompts':[dict(id=self.image, revision=1, description='VLM new', scene='New scene')]}
        with patch('tela_hub.dispatch.Transport') as transport:
            transport.return_value.rpc.return_value = response.copy()
            Dispatcher(self.h).tick(j)
            transport.return_value.rpc.return_value = dict(response, log='')
            Dispatcher(self.h).tick(self.h.job(j['id']))
        self.assertEqual(2, self.h.asset(self.image)['revision'])
        self.assertEqual('hello\n', self.h.logs(j['id'])['text'])
        self.assertEqual('', self.h.logs(j['id'], 6)['text'])

    def test_failed_prompt_batch_imports_committed_results_once(self):
        b=self.plan(kind='motion_prompt');self.h.enqueue(b['id']);j=self.h.claim('local')
        response=dict(status='failed',files={},log='',error='1/2 images failed',
                      prompts=[dict(id=self.image,revision=1,description='Valid partial result',scene='Valid scene')])
        with patch('tela_hub.dispatch.Transport') as transport:
            transport.return_value.rpc.side_effect=lambda *a:dict(response)
            Dispatcher(self.h).tick(j)
            Dispatcher(self.h).tick(self.h.job(j['id']))
        self.assertEqual('failed',self.h.job(j['id'])['status'])
        self.assertEqual('Valid partial result',self.h.asset(self.image)['description'])
        self.assertEqual(2,self.h.asset(self.image)['revision'])

    def test_agent_collects_only_completed_image_receipts(self):
        folder=Path(self.temp.name)/'worker'
        stage=folder/'vlm/ref_pics'
        stage.mkdir(parents=True)
        config=dict(kind='motion_prompt',images=[dict(id='ok',name='ok.png',revision=2),
                                                dict(id='bad',name='bad.png',revision=1)])
        for name in ('ok.png','bad.png'):
            (stage/(name+'.description.txt')).write_text('Character',encoding='utf-8')
        (stage/'ok.png.scene.txt').write_text('Scene',encoding='utf-8')
        self.assertEqual([],agent.prompt_results(folder,config,partial=True))
        agent.atomic(folder/'vlm/.vlm-prompts/completed.json',dict(images=['ok.png']))
        result=agent.prompt_results(folder,config,partial=True)
        self.assertEqual(['ok'],[r['id'] for r in result])
        self.assertEqual(2,result[0]['revision'])

    def test_terminal_log_backlog_is_drained_before_slot_release(self):
        b=self.plan();self.h.enqueue(b['id']);j=self.h.claim('local')
        snapshot=dict(status='failed',log=base64.b64encode(b'part').decode(),offset=4,log_bytes=8)
        with patch('tela_hub.dispatch.Transport') as transport:
            transport.return_value.rpc.return_value=snapshot
            Dispatcher(self.h).tick(j)
        self.assertEqual('collecting',self.h.job(j['id'])['status'])
        snapshot=dict(status='failed',log=base64.b64encode(b'end!').decode(),offset=8,log_bytes=8)
        with patch('tela_hub.dispatch.Transport') as transport:
            transport.return_value.rpc.return_value=snapshot
            Dispatcher(self.h).tick(self.h.job(j['id']))
        self.assertEqual('failed',self.h.job(j['id'])['status'])
        self.assertEqual('partend!',self.h.logs(j['id'])['text'])

    def test_agent_launch_is_idempotent_and_rejects_changed_config(self):
        base = Path(self.temp.name) / 'agent'
        config = {'kind':'motion'}
        with patch.object(agent, 'detached', return_value=Mock(pid=os.getpid())) as launch:
            a = agent.rpc(base, dict(action='launch', id='safe', config=config))
            b = agent.rpc(base, dict(action='launch', id='safe', config=config))
        self.assertEqual(1, launch.call_count)
        self.assertEqual(a['key'], b['key'])
        with self.assertRaises(ValueError): agent.rpc(base, dict(action='launch', id='safe', config={'kind':'lip'}))

    def test_pid_reuse_and_stale_lock(self):
        self.assertFalse(agent.owns_process({'pid':os.getpid(), 'pid_stamp':'different-boot'}))
        lock = Path(self.temp.name) / 'gpu.lock'
        agent.atomic(lock, {'host':socket.gethostname(), 'pid':os.getpid()})
        self.assertFalse(agent.clean_dead_lock(lock))
        agent.atomic(lock, {'host':socket.gethostname(), 'pid':999999999})
        self.assertTrue(agent.clean_dead_lock(lock))

    def test_invalid_ids_and_refs_are_rejected(self):
        for bad in ('../oops', '/tmp/x', 'hello;echo'):
            with self.assertRaises(ValueError): agent.safe_id(bad)
        with self.assertRaises(ValueError): self.plan(prompt='Use <Picture 2>')
        with self.assertRaises(ValueError): self.plan(seed=-1)
        with self.assertRaises(ValueError): self.plan(size='831x1504')

    def test_media_range_and_api_authorization(self):
        server = Server(('127.0.0.1', 0), Handler)
        server.service = Service(self.h, server.server_port)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_port}'
        data = b'0123456789'
        a = self.h.asset(self.image); (self.h.data / 'blobs' / a['blob']).write_bytes(data)
        with urlopen(Request(base + '/media/asset/' + self.image, headers={'Range':'bytes=2-5'})) as response:
            self.assertEqual(206, response.status); self.assertEqual(b'2345', response.read())
        request = Request(base + '/api/call', data=b'{"op":"machines.list"}', headers={'Content-Type':'application/json'})
        with self.assertRaises(HTTPError) as error: urlopen(request)
        self.assertEqual(403, error.exception.code)
        error.exception.close()
        request.add_header('X-Hub-Token', self.h.token()); request.add_header('Origin', 'https://untrusted.example')
        with self.assertRaises(HTTPError) as error: urlopen(request)
        self.assertEqual(403, error.exception.code)
        error.exception.close()

    @unittest.skipUnless((REPO / 'work/swap-ab-20261209/B_specific.mp4').exists(), 'Existing real clip required')
    def test_detached_agent_recovery_and_half_size_comparison(self):
        base = Path(self.temp.name) / 'agent'
        scripts = base / 'bin'
        scripts.mkdir(parents=True)
        shutil.copy2(Path(agent.__file__), scripts / 'agent.py')
        shutil.copy2(REPO / 'tools/quiet_process.py', scripts / 'quiet_process.py')
        # This deterministic CPU-only adapter exercises the agent, not H3 quality.
        # First attempt stops after segment 1; next attempt must reuse it.
        engine = '''import sys,argparse,json,pathlib,time,shutil
p=argparse.ArgumentParser();p.add_argument('mode');p.add_argument('--output');p.add_argument('--input');a,_=p.parse_known_args()
o=pathlib.Path(a.output);w=o.with_suffix('.work');w.mkdir(exist_ok=True);s=w/'state.json'
state=json.loads(s.read_text()) if s.exists() else {'status':'partial','segments':{},'identity':{'schedule':[{},{}]}}
if not state['segments']:
 state['segments']['0']={};s.write_text(json.dumps(state));print('segment 1 committed',flush=True);time.sleep(120)
assert '--resume' in sys.argv
print('reused segment 1; rendering segment 2',flush=True)
shutil.copy2(a.input,o);state['segments']['1']={};state['status']='complete';s.write_text(json.dumps(state))
'''
        (scripts / 'long_render.py').write_text(engine)
        blobs = base / 'blobs'; blobs.mkdir()
        shutil.copy2(REPO / 'work/swap-ab-20261209/B_specific.mp4', blobs / 'video.mp4')
        (blobs / 'image.png').write_bytes(b'image')
        config = dict(kind='motion',machine=dict(python=sys.executable,tela='unused',preset='unused',env={},wait_for_gpu=False),
                      images=[dict(blob='image.png')],source=dict(blob='video.mp4'),prompt='test adapter',
                      size='832x1504',ref_size='0.92mp',guide_size='0.28mp',chunk_seconds=10,
                      context_seconds=.5,seed=42)
        private_home = Path(self.temp.name) / 'home'; private_home.mkdir()
        env = dict(os.environ, USERPROFILE=str(private_home), HOME=str(private_home))
        command = [sys.executable,str(scripts / 'agent.py'),'--base',str(base)]
        def rpc(action, **kw):
            r=subprocess.run(command,input=json.dumps(dict(action=action,id='integration',**kw)).encode(),
                             capture_output=True,env=env,timeout=20)
            data=json.loads(r.stdout)
            if 'error' in data: raise RuntimeError(data['error'])
            return data['result']
        rpc('launch',config=config)
        folder = base / 'jobs/integration'
        for _ in range(60):
            state=agent.read(folder/'status.json',{})
            if (folder/'output.work/state.json').exists(): break
            time.sleep(.2)
        self.assertTrue((folder/'output.work/state.json').exists())
        pid=state.get('pid')
        self.assertTrue(agent.alive(pid))
        # Abrupt agent exit models a reboot. Windows Job Object must kill child.
        if os.name=='nt':
            subprocess.run(['taskkill','/PID',str(pid),'/F'],capture_output=True,check=True)
        else:
            os.killpg(state['child_pid'], 9);os.kill(pid,9)
        for _ in range(50):
            if not agent.alive(state.get('child_pid')): break
            time.sleep(.1)
        self.assertFalse(agent.alive(state.get('child_pid')))
        state=agent.read(folder/'status.json');state['updated']=0;agent.atomic(folder/'status.json',state)
        self.assertEqual('interrupted',rpc('snapshot')['status'])
        rpc('launch',config=config)
        # Duplicate launch while recovering must not start a second renderer.
        rpc('launch',config=config)
        for _ in range(100):
            result=rpc('snapshot')
            if result['status'] in agent.TERMINAL: break
            time.sleep(.25)
        self.assertEqual('succeeded',result['status'],(folder/'run.log').read_text())
        self.assertIn('reused segment 1', (folder/'run.log').read_text())
        output=folder/'comparison.mp4'
        info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(output)]))
        v=next(s for s in info['streams'] if s['codec_type']=='video')
        self.assertEqual((808,720),(v['width'],v['height']))

    def test_external_gpu_guard_waits_and_cancels(self):
        folder = Path(self.temp.name) / 'guard'; folder.mkdir()
        with patch.object(agent.subprocess, 'check_output', side_effect=['98','0']), patch.object(agent.time, 'sleep') as sleep:
            agent.wait_gpu_idle(folder, {})
            self.assertEqual(1,sleep.call_count)
        (folder/'cancel').touch()
        with self.assertRaises(InterruptedError): agent.wait_gpu_idle(folder,{})

    def test_uncommitted_publication_is_preserved_for_verified_reassembly(self):
        folder=Path(self.temp.name)/'repair';folder.mkdir()
        (folder/'output.mp4').write_bytes(b'published but uncommitted')
        agent.atomic(folder/'output.work/state.json',dict(status='partial',identity={'schedule':[{},{}]},segments={'0':{},'1':{}}))
        agent.preserve_uncommitted(folder,folder/'run.log')
        self.assertFalse((folder/'output.mp4').exists())
        saved=list(folder.glob('output.uncommitted.*.mp4'))
        self.assertEqual(b'published but uncommitted',saved[0].read_bytes())
        (folder/'output.mp4').write_bytes(b'incomplete')
        agent.atomic(folder/'output.work/state.json',dict(status='partial',identity={'schedule':[{},{}]},segments={'0':{}}))
        with self.assertRaises(RuntimeError):agent.preserve_uncommitted(folder,folder/'run.log')
        self.assertTrue((folder/'output.mp4').exists())

    def test_corrupt_remote_blob_is_not_reused(self):
        base=Path(self.temp.name)/'cache';(base/'blobs').mkdir(parents=True)
        content=b'asset';key=__import__('hashlib').sha256(content).hexdigest()+'.png'
        path=base/'blobs'/key;path.write_bytes(b'corrupt')
        self.assertFalse(agent.rpc(base,dict(action='have',blobs=[key]))[key])
        path.write_bytes(content)
        self.assertTrue(agent.rpc(base,dict(action='have',blobs=[key]))[key])


if __name__ == '__main__':
    unittest.main()
