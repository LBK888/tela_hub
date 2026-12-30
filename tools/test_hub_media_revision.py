"""Generated-media reuse, timing, fixed model policy and automatic face-mask contracts."""
import hashlib,json,unittest,sys
from unittest.mock import patch
from pathlib import Path
import test_tela_hub as fixtures
from tela_hub import native_job,model_store
from tela_hub.core import Hub
from tela_hub.service import Service
from tela_hub.catalog import TASKS

class MediaRevisionTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.HubTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.h=self.f.h
 def plan(self,kind,**kwargs):return self.h.plan(dict(kind=kind,machine='local',**kwargs))
 def completed(self,ext,kind='image'):
  j=self.plan(kind,images=[self.f.image])['jobs'][0];p=self.h.data/'results'/(j['id']+'.'+ext);data=b'valid fixture '+ext.encode();p.write_bytes(data)
  remote={'status':'succeeded','elapsed_seconds':12.75,'updated':200,'files':{'output.'+ext:{'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}}}
  self.h.update_job(j['id'],'succeeded',remote);return j,p,remote
 def test_all_media_results_can_be_named_and_reused_without_moving_finals(self):
  for ext,category in [('png','ref_char'),('mp4','ref_vids'),('wav','ref_voice'),('safetensors','ref_mods')]:
   j,p,r=self.completed(ext)
   with patch('tela_hub.core.media_info',return_value={'streams':[{'codec_type':'audio' if ext=='wav' else 'video'}]}):
    a=Service(self.h).call('jobs.import_result',{'id':j['id'],'artifact':'output.'+ext,'name':'我的成品','category':category})
    b=self.h.import_result(j['id'],'新版成品',category,'output.'+ext)
   self.assertEqual(a['id'],b['id']);self.assertEqual('新版成品.'+ext,b['name']);self.assertTrue(p.is_file())
   self.assertEqual(12.75,self.h.job(j['id'])['elapsed_seconds'])
   p.unlink();self.assertTrue((self.h.data/'blobs'/a['blob']).is_file())
 def test_gallery_task_input_does_not_publish_or_rename(self):
  j,p,r=self.completed('png')
  args=dict(id=j['id'],name=j['id'],task_only=True)
  with patch('tela_hub.core.media_info',return_value={'streams':[{'codec_type':'video'}]}):
   a=Service(self.h).call('jobs.import_result',args)
   self.assertTrue(a['task_only'])
   self.assertEqual(r,self.h.job(j['id'])['remote'])
   b=self.h.import_result(j['id'],'My favorite')
   again=Service(self.h).call('jobs.import_result',args)
   self.assertEqual(a['id'],b['id'])
   self.assertEqual('My favorite.png',again['name'])
   self.assertFalse(again['task_only'])
 def test_result_import_rejects_missing_changed_uncollected_and_wrong_categories(self):
  j,p,r=self.completed('png')
  for name,category in [('../bad','ref_pics'),('Image','ref_voice')]:
   with self.assertRaises(ValueError):self.h.import_result(j['id'],name,category)
  self.h.update_job(j['id'],'collecting',r)
  with self.assertRaises(ValueError):self.h.import_result(j['id'],'Image')
  self.h.update_job(j['id'],'succeeded',r);p.write_bytes(b'changed')
  with self.assertRaises(ValueError):self.h.import_result(j['id'],'Image')
 def test_actual_elapsed_and_legacy_estimates_are_distinguished(self):
  j,p,r=self.completed('png');self.assertEqual((12.75,False),(self.h.job(j['id'])['elapsed_seconds'],self.h.job(j['id'])['elapsed_estimated']))
  r.pop('elapsed_seconds');r['updated']=1000;r['child_pid_stamp']=str(int((900+11644473600)*10000000));self.h.update_job(j['id'],'succeeded',r)
  self.assertEqual((100,False),(self.h.job(j['id'])['elapsed_seconds'],self.h.job(j['id'])['elapsed_estimated']))
  r.pop('child_pid_stamp');self.h.update_job(j['id'],'succeeded',r);self.assertTrue(self.h.job(j['id'])['elapsed_estimated'])
 def test_sulphur_policy_overrides_stale_model_and_vae_quantization(self):
  m=self.h.machine('local');m['model_policy']={'checkpoint':native_job.SULPHUR,'video_vae':native_job.VIDEO_INT8}
  explicit={'checkpoint':'old-nvfp4','video_vae':'old-int8','video_vae_decode':'old-int8','quant':{'vae-video-enc':'int8','vae-video-dec':'int8'},'lora':['lightx2v_turbo_fusion.safetensors:1:fold']}
  for kind in ('keyframe_video','reference_video','talking_video','pi_video','facefix','multi_reference'):
   o=native_job.merged_options(kind,m,explicit)
   self.assertEqual(native_job.SULPHUR,o['checkpoint']);self.assertEqual(native_job.VIDEO_INT8,o['video_vae']);self.assertEqual(o['video_vae'],o['video_vae_decode'])
   self.assertEqual({'vae-video-enc':'int8','vae-video-dec':'int8'},o['quant']);self.assertEqual(['none'],o['lora'])
  m['model_profiles']={'image':dict(checkpoint=native_job.SULPHUR,steps=8,shift='12/3')}
  for kind in ('image','image_edit'):
   o=native_job.merged_options(kind,m,{})
   self.assertEqual(native_job.MODEL_NAMES['image'][0],o['checkpoint'])
   self.assertEqual('auto',o['image_vae'])
   self.assertNotIn('steps',o)
   self.assertEqual(o,native_job.resolve_profile(dict(kind=kind,machine=m,options=o)))
  o=native_job.apply_model_policy('viggle_swap',m,explicit);self.assertEqual('old-nvfp4',o['checkpoint']);self.assertEqual(native_job.VIDEO_INT8,o['video_vae_decode'])
  o=native_job.apply_model_policy('anyflow_video',m,{'lora':['anyflow:1:branch']});self.assertEqual(['anyflow:1:branch'],o['lora'])
 def test_model_installer_does_not_reinstall_low_precision_h3_under_policy(self):
  m=self.h.machine('local');m['model_policy']={'checkpoint':native_job.SULPHUR}
  with patch('tela_hub.model_store.blackwell',return_value=True):specs=model_store.specifications(m)
  ids={x['id'] for x in specs};self.assertTrue({'sulphur','sam3','video_vae','image','image_vae'}<=ids);self.assertFalse({'fl2va','ref2va_base','pi_base','video_vae_decode'}&ids)
  self.assertEqual(native_job.VIDEO_INT8,next(x for x in specs if x['id']=='video_vae')['name'])
  plain=dict(m);plain.pop('model_policy');self.assertNotIn('sulphur',{x['id'] for x in model_store.specifications(plain)})
  self.assertEqual(64,len(next(x for x in specs if x['id']=='sam3')['sha256']))
 def test_starter_weights_match_new_install_preset(self):
  m=self.h.machine('local')
  specs=model_store.specifications(m,['starter_ref2va','starter_text','video_vae_decode','audio_vae'])
  with open(m['preset'],encoding='utf-8') as source:
   names={line.strip().split('=',1)[1] for line in source if line.strip().endswith('.safetensors')}
  self.assertEqual(names,{item['name'] for item in specs})
  self.assertTrue(all(item['repo'] and len(item['sha256'])==64 and item['bytes']>0 for item in specs))
 def test_stock_kyoto_preset_matches_installer_and_preserves_custom_policy(self):
  from tela_hub import service
  from unittest.mock import Mock
  m=self.h.machine('local')
  hub=Mock()
  hub.machine.return_value=m
  service.kyoto_draft(hub,'local')
  args=hub.plan.call_args.args[0]
  self.assertEqual('multi_reference',args['kind'])
  self.assertIn('<d>[Japanese]',args['prompt'])
  self.assertEqual(1727147083,args['seed'])
  preset=Path(args['options']['preset']).read_text(encoding='utf-8')
  entries=model_store.specifications(m,['starter_ref2va','starter_text','starter_pika','video_vae_decode','audio_vae'])
  for entry in entries:self.assertIn(entry['name'],preset)
  m['model_policy']={'checkpoint':native_job.SULPHUR}
  service.kyoto_draft(hub,'local')
  self.assertNotIn('preset',hub.plan.call_args.args[0]['options'])
 def test_facefix_automatic_and_manual_masks_are_exclusive(self):
  a=self.plan('facefix',images=[self.f.image],options={'canvas_id':self.f.source})['jobs'][0]['config']
  self.assertEqual('sam3',a['options']['auto_mask']);self.assertNotIn('mask_id',a['options'])
  a['_prepared_media']={'canvas_id':'prepared.mp4','mask_id':'generated-mask.mp4'}
  folder=Path(self.f.temp.name);args,_=native_job.command(a,folder,folder,False)
  self.assertIn('generated-mask.mp4:feather=12',args);self.assertIn('--facefix',args)
  still=self.plan('facefix',options={'canvas_id':self.f.image})['jobs'][0]['config']
  self.assertEqual('png',still['output_ext']);self.assertNotIn('audio',still['options'])
  mask=self.f.add_asset('ref_masks','mask.png','e'*64+'.png')
  a=self.plan('facefix',images=[self.f.image],options={'canvas_id':self.f.source,'mask_id':mask})['jobs'][0]['config']
  self.assertNotIn('auto_mask',a['options'])
  for opts in ({'auto_mask':'sam3','mask_id':mask},{'auto_mask':'sam3','sam3_threshold':1.5},{'auto_mask':'sam3','mask_chunk_frames':0}):
   with self.assertRaises(ValueError):self.plan('facefix',options=dict(opts,canvas_id=self.f.source))
 def test_gpu_child_identity_is_recorded_for_sampler_and_sam_preprocessing(self):
  folder=Path(self.f.temp.name)
  native_job.tracked_process([sys.executable,'-c','import time;time.sleep(.1)'],folder)
  owner=json.loads((folder/'native-child.json').read_text())
  self.assertTrue(owner['pid']);self.assertTrue(owner['pid_stamp'])

if __name__=='__main__':unittest.main()
