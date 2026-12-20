"""CLI/UI parity and agent discovery regressions; never start GPU workers."""
import contextlib
import io
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tela_hub import cli
from tela_hub.catalog import TASKS, catalog
from tela_hub.contract import OPERATIONS
from tela_hub.core import Hub
from tela_hub.service import Service, filter_list


class AgentCliTests(unittest.TestCase):
    def run_cli(self, argv, stdin=''):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys,'argv',['tela-hub',*argv]), patch.object(sys,'stdin',io.StringIO(stdin)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), patch.object(cli,'call',return_value={'ok':True}) as call:
            code=cli.main()
        return code,out.getvalue(),err.getvalue(),call

    def test_discovery_uses_shared_service(self):
        for command in ('catalog','capabilities'):
            code,out,err,call=self.run_cli([command])
            self.assertEqual((0,'',{'ok':True}),(code,err,json.loads(out)))
            self.assertEqual((command,{}),call.call_args.args[2:])
        service=Service(Hub(Path(tempfile.gettempdir())/'unused-hub-manifest'))
        self.assertEqual(set(service.operations({})),set(OPERATIONS))
        result=service.call('capabilities')
        self.assertEqual(set(TASKS),set(result['catalog']['tasks']))
        self.assertIn('shots',result['operations']['jobs.edit']['optional'])
        self.assertIn('elapsed_seconds',result['operations']['jobs.results']['summary'])

    def test_every_ui_operation_is_discoverable(self):
        source='\n'.join(p.read_text(encoding='utf-8-sig') for p in Path(cli.__file__).with_name('static').glob('*.js'))
        operations=set(re.findall(r"api\('([^']+)'",source))
        self.assertGreater(len(operations),25)
        self.assertFalse(operations-set(OPERATIONS))

    def test_studio_agent_commands(self):
        for argv,op,expected in [
            (['machines','loras','local'],'machines.loras',{'id':'local'}),
            (['machines','h3-models','local'],'machines.h3_models',{'id':'local'}),
            (['machines','set-default-vram','local','--vram-gb','29'],'machines.set_default_vram',dict(id='local',vram_gb=29)),
            (['machines','set-default-vram','remote','--unlimited-vram'],'machines.set_default_vram',dict(id='remote',vram_gb=None)),
            (['machines','set-comfy-root','remote','--path','/opt/ComfyUI'],'machines.set_comfy_root',{'id':'remote','comfy_root':'/opt/ComfyUI'}),
            (['machines','set-comfy-root','local','--clear'],'machines.set_comfy_root',{'id':'local','comfy_root':''}),
            (['jobs','regenerate','j'],'jobs.regenerate',dict(id='j',enqueue=False,same_seed=False)),
            (['jobs','pose-image','j','--revision','4','--choice','original'],'jobs.pose_image',dict(id='j',revision=4,choice='original')),
            (['jobs','align-pose','j','--revision','5','--hint','wave'],'jobs.align_pose',dict(id='j',revision=5,method='ideogram',enhance=False,auto_enqueue=False,hint='wave')),
            (['batches','align-pose','b','--job','a:2','--job','c:4','--method','outline','--enhance','--auto-enqueue'],
             'batches.align_pose',dict(id='b',revisions={'a':2,'c':4},method='outline',enhance=True,auto_enqueue=True)),
        ]:
            code,_,err,call=self.run_cli(argv)
            self.assertEqual((0,''),(code,err))
            self.assertEqual((op,expected),call.call_args.args[2:])
        for argv in ([],['--job','a'],['--job','a:2','--job','a:3'],['--all','--failed']):
            code,_,_,call=self.run_cli(['batches','align-pose','b',*argv])
            self.assertEqual(1,code);call.assert_not_called()

    def test_discoverable_render_flags(self):
        tasks=catalog()['tasks']
        self.assertIn('outline',tasks['motion']['pose_methods'])
        self.assertEqual(['fold'],tasks['ideogram_edit']['lora_modes'])
        self.assertIn('seedvr2-7b',tasks['upscale']['upscalers'])
        self.assertIn('speed',tasks['motion']['spectral_modes'])
        for kind,flags,expected in [
                ('image',['--lora','a:0.8:fold','--lora','b:0.1:branch','--spectral','speed'],
                 dict(lora=['a:0.8:fold','b:0.1:branch'],spectral='speed')),
                ('extend',['--anchor-frames','39','--anchor-audio','--no-soft-anchor'],
                 dict(anchor_frames=39,anchor_audio=True,soft_anchor=False)),
                ('upscale',['--upscaler','seedvr2-7b:x2'],dict(upscaler='seedvr2-7b:x2')),
                ('ideogram_edit',['--snapback','on'],dict(snapback='on'))]:
            code,_,err,call=self.run_cli(['batches','plan','--machine','local','--kind',kind,*flags])
            self.assertEqual((0,''),(code,err))
            self.assertEqual(call.call_args.args[3]['options'],expected)

    def test_pose_scope_uses_current_revisions(self):
        batch=dict(jobs=[dict(id=str(i),revision=i,status=status,pose_alignment=dict(status=pose))
                         for i,(status,pose) in enumerate([('draft','failed'),('draft','succeeded'),('queued','failed')])])
        with patch.object(cli,'call',return_value=batch):
            for scope,selection in [('--all',{'0':0,'1':1}),('--failed',{'0':0})]:
                args=cli.parser().parse_args(['batches','align-pose','b',scope])
                self.assertEqual(cli.pose_request(args,None,None)['revisions'],selection)

    def test_maintenance_and_models(self):
        for argv,op,payload in [
            (['maintenance','prepare','update_tela','--machine','gb10'],'maintenance.prepare',{'kind':'update_tela','machine':'gb10','options':{}}),
            (['maintenance','enqueue','preview-id'],'maintenance.enqueue',{'id':'preview-id'}),
            (['models','check','--machine','local','--model','sam3','--model','h3'],'models.check',{'machine':'local','models':['sam3','h3']}),
        ]:
            code,_,err,call=self.run_cli(argv)
            self.assertEqual((0,''),(code,err));self.assertEqual((op,payload),call.call_args.args[2:])

    def test_enhancement_calls(self):
        code,_,err,call=self.run_cli(['batches','enhance','d','--job','a','--job','b','--machine','local','--brief','hi'])
        self.assertEqual((0,''),(code,err))
        self.assertEqual(('batches.enhance',dict(id='d',ids=['a','b'],machine='local',route='auto',brief='hi',auto_apply=True)),call.call_args.args[2:])
        code,_,err,call=self.run_cli(['batches','enhance','d','--review-only'])
        self.assertEqual((0,''),(code,err))
        self.assertFalse(call.call_args.args[3]['auto_apply'])
        code,_,err,call=self.run_cli(['batches','apply-enhancements','d'])
        self.assertEqual((0,''),(code,err))
        self.assertEqual(('batches.apply_enhancements',dict(id='d')),call.call_args.args[2:])

    def test_vram_and_individual_stop_calls(self):
        cases=[
            (['batches','resources','b','--unlimited-vram'],'batches.resources',{'id':'b','vram_gb':None}),
            (['jobs','edit','j','--revision','1','--vram-gb','12'],'jobs.edit',{'id':'j','revision':1,'vram_gb':12}),
            (['jobs','edit','j','--revision','2','--unlimited-vram'],'jobs.edit',{'id':'j','revision':2,'vram_gb':None}),
            (['jobs','skip','j','--revision','3'],'jobs.skip',{'id':'j','revision':3}),
            (['jobs','cancel','j','--revision','4'],'jobs.cancel',{'id':'j','revision':4}),
        ]
        for argv,op,payload in cases:
            code,_,err,call=self.run_cli(argv)
            self.assertEqual((0,''),(code,err));self.assertEqual((op,payload),call.call_args.args[2:])

    def test_stdin_and_file_json(self):
        payload={'prompt':'自由格式 中文 <Picture 1>','options':{'first_frame_ids':['a','b'],'last_frame_ids':['c']}}
        code,_,_,call=self.run_cli(['call','batches.plan','@-'],json.dumps(payload))
        self.assertEqual(0,code);self.assertEqual(payload,call.call_args.args[-1])
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'request.json';path.write_text(json.dumps(payload),encoding='utf-8-sig')
            code,_,_,call=self.run_cli(['call','batches.plan','--file',str(path)])
            self.assertEqual(0,code);self.assertEqual(payload,call.call_args.args[-1])

    def test_shots_edit_and_import_name(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'shots.json';shots=[{'prompt':'A continuous shot','seconds':3,'seed':42}]
            path.write_text(json.dumps(shots),encoding='utf-8')
            code,_,_,call=self.run_cli(['jobs','edit','j','--revision','2','--shots-file',str(path)])
            self.assertEqual(0,code);self.assertEqual(('jobs.edit',{'id':'j','revision':2,'shots':shots}),call.call_args.args[2:])
            code,_,_,call=self.run_cli(['assets','import',str(path),'--category','ref_mods','--name','New reference'])
            self.assertEqual(0,code);self.assertEqual('New reference',call.call_args.args[-1]['name'])

    def test_filtered_paging(self):
        code,_,_,call=self.run_cli(['batches','list','--machine','gb10','--status','succeeded','--limit','12','--offset','24','--newest'])
        self.assertEqual(0,code);self.assertEqual({'machine':'gb10','status':'succeeded','limit':12,'offset':24,'newest':True},call.call_args.args[-1])
        items=[{'id':str(i),'name':'clip '+str(i),'machine':'gb10','status':'succeeded'} for i in range(80)]
        seen=[]
        for offset in range(0,80,12): seen.extend(filter_list(items,{'offset':offset,'limit':12,'newest':True}))
        self.assertEqual(list(reversed(items)),seen)
        self.assertEqual([],filter_list(items,{'limit':0}))
        self.assertEqual(items,filter_list(items,{}))
        batches=[dict(created=1,completed_at=9),dict(created=2,completed_at=6),dict(created=3,completed_at=7)]
        self.assertEqual([batches[0],batches[2]],filter_list(batches,dict(newest=True,limit=2)))
        self.assertEqual([items[3]],filter_list(items,{'search':'CLIP 3','limit':1}))
        for args in ({'limit':-1},{'offset':True},{'limit':'12'}):
            with self.assertRaises(ValueError):filter_list(items,args)

    def test_errors_are_json_without_dispatch(self):
        for argv in (['jobs','edit','j'],['call','state','[]'],['call','state','{bad'],['models','check']):
            code,out,err,call=self.run_cli(argv)
            self.assertEqual((1,''),(code,out));self.assertIsInstance(json.loads(err)['error'],str);call.assert_not_called()

    def test_service_filtered_listing_preserves_contract(self):
        with tempfile.TemporaryDirectory() as temp:
            h=Hub(Path(temp));h.bootstrap();service=Service(h)
            self.assertEqual(h.batches(),service.call('batches.list'))
            self.assertEqual([],service.call('assets.list',{'limit':0}))
            with self.assertRaises(ValueError):service.call('state',[])
            with self.assertRaises(ValueError):service.call('not.an.operation')

    def test_bilingual_catalog_is_copy_and_has_complete_translations(self):
        result=catalog()
        for key,t in result['tasks'].items():
            self.assertTrue(t['label_en']);self.assertFalse(any('\u3400'<=c<='\u9fff' for c in t['label_en']+t['help_en']))
            for r in t.get('form',{}).get('roles',{}).values():self.assertTrue(r['label_en'])
            self.assertNotIn('label_en',TASKS[key])
            if 'prompt_template' in t:self.assertEqual(TASKS[key]['prompt_template'],t['prompt_template'])
        result['tasks']['motion']['label']='mutated'
        self.assertNotEqual('mutated',TASKS['motion']['label'])

    def test_shell_translation_coverage(self):
        static=Path(cli.__file__).with_name('static')
        dictionary=json.loads((static/'i18n-en.json').read_text(encoding='utf-8'))
        phrases=re.findall(r'data-i18n(?:-aria-label)?="([^"]+)"',(static/'index.html').read_text(encoding='utf-8'))
        self.assertTrue(phrases)
        for phrase in phrases:self.assertIn(phrase,dictionary)

    @unittest.skipUnless(shutil.which('node'),'Node is only needed for UI regression tests')
    def test_i18n_interpolations_are_opaque(self):
        subprocess.run(['node',str(Path(__file__).with_name('test_hub_i18n.mjs'))],check=True,capture_output=True,text=True)

if __name__=='__main__':unittest.main()
