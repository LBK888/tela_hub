"""Library deletion preserves frozen jobs; gallery targets never become guide references."""
import json,unittest
from pathlib import Path
from unittest.mock import patch
import test_tela_hub as fixtures
from tela_hub import native_job
from tela_hub.service import Service

class LibraryGalleryTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.HubTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.h=self.f.h
 def test_usage_survives_cleanup_but_links_require_available_outputs(self):
  from tela_hub.artifacts import result_path
  service=Service(self.h)
  a=self.f.image
  b=self.f.plan(kind='multi_reference',voices=[self.f.voice])
  j=b['jobs'][0]['id']
  path=result_path(self.h.data,j,'output.mp4')
  def count(key):
   items=service.call('assets.list')
   return next(x['usage_count'] for x in items if x['id']==key)
  self.assertEqual(0,count(a))
  remote={'files':{'output.mp4':{'bytes':3}}}
  self.h.update_job(j,'succeeded',remote)
  self.assertEqual(1,count(a))
  self.assertEqual([],service.call('assets.usage',dict(id=a)))
  path.write_bytes(b'abc')
  self.assertEqual([1,1,1],[count(k) for k in (a,self.f.voice,self.f.source)])
  self.assertEqual([j],[r['id'] for r in service.call('assets.usage',dict(id=a))])
  self.h.update_job(j,'succeeded',dict(remote,recycled=remote['files']))
  path.unlink()
  self.assertEqual(1,count(a))
  self.assertEqual([],service.call('assets.usage',dict(id=a)))
  path.write_bytes(b'abc')
  self.assertEqual(1,count(a))
  with self.h.db(True) as db:db.execute("UPDATE batches SET deleted=1 WHERE id=?",(b['id'],))
  self.assertEqual(1,count(a))
  self.assertEqual([],service.call('assets.usage',dict(id=a)))
 def test_comfy_shutdown_is_scoped_to_our_prompt(self):
  from tela_hub import comfy_job
  folder=self.h.data
  (folder/'cancel').touch()
  (folder/'comfy-request.json').write_text(json.dumps({'prompt_id':'our-id'}))
  with patch.object(comfy_job,'request',side_effect=[{'cancelled':True},{'queue_running':[[0,'someone-else']],'queue_pending':[]}]) as rpc:
   with self.assertRaises(InterruptedError):comfy_job.run({'comfy':{'port':8188}},folder,folder)
   self.assertEqual(['/api/jobs/our-id/cancel','/queue'],[call.args[1] for call in rpc.call_args_list])
 def test_shutdown_preserves_history_and_drafts_and_blocks_new_dispatch(self):
  service=Service(self.h)
  draft=self.f.plan()
  active=self.f.plan()
  queued=self.f.plan()
  for b in (active,queued):self.h.enqueue(b['id'])
  job=self.h.claim('local')
  with self.assertRaises(ValueError):service.call('hub.shutdown',{'confirm':'false'})
  self.assertFalse(self.h.closing.is_set())
  self.assertEqual(dict(stopping=True,active=1,queued=1),service.call('hub.shutdown',{'confirm':True}))
  self.assertEqual('draft',self.h.batch(draft['id'])['status'])
  self.assertEqual('cancelled',self.h.batch(queued['id'])['status'])
  self.assertEqual('cancelling',self.h.claim('local')['status'])
  self.assertEqual(job['config'],self.h.job(job['id'])['config'])
  self.h.update_job(job['id'],'cancelled')
  self.assertIsNone(self.h.claim('local'))
  with self.assertRaises(ValueError):service.call('batches.enqueue',{'id':draft['id']})
 def test_delete_hides_library_item_but_keeps_frozen_job_and_restore_reuses_id(self):
  source=Path(self.f.temp.name)/'restore.png';source.write_bytes(b'fixture-library-original')
  info=self.h.asset(self.f.image)['info']
  with patch('tela_hub.core.media_info',return_value=info):a=self.h.asset_import(source,'ref_pics')
  job=self.f.plan(images=[a['id']],prompt='A person waves.')['jobs'][0]
  result=Service(self.h).call('assets.delete',dict(id=a['id'],revision=a['revision']))
  self.assertTrue(result['job_files_preserved']);self.assertNotIn(a['id'],{x['id'] for x in self.h.assets()})
  self.assertEqual(a['blob'],self.h.job(job['id'])['config']['images'][0]['blob'])
  self.assertTrue((self.h.data/'blobs'/a['blob']).is_file());self.assertTrue(source.is_file())
  with self.assertRaises(ValueError):self.f.plan(images=[a['id']],prompt='A person waves.')
  with self.assertRaises(ValueError):self.h.asset_delete(a['id'],a['revision'])
  with patch('tela_hub.core.media_info',return_value=info):restored=self.h.asset_import(source,'ref_pics','restored.png')
  self.assertEqual(a['id'],restored['id']);self.assertFalse(restored['deleted']);self.assertGreater(restored['revision'],a['revision']);self.assertEqual('restored.png',restored['name'])
 def test_deleting_an_asset_does_not_resurrect_it_when_vlm_finishes(self):
  a=self.h.asset(self.f.character);self.h.asset_delete(a['id'],a['revision'])
  with self.h.db(True) as db:self.assertTrue(self.h.merge_prompt(db,dict(id=a['id'],revision=a['revision'],description='Later VLM text',scene='')))
  self.assertTrue(self.h.asset(a['id'])['deleted']);self.assertEqual(a['description'],self.h.asset(a['id'])['description'])
 def test_facefix_source_dimensions_and_independent_overrides(self):
  def plan(**settings):
   return self.h.plan(dict(kind='facefix',machine='local',sources=[self.f.source],**settings))['jobs'][0]['config']
  default=plan()
  self.assertEqual(('1080x1920','1088x1920','original',None),
                   tuple(default[k] for k in ('final_size','size','aspect_ratio','megapixels')))
  limited=plan(megapixels=1.2)
  self.assertEqual('original',limited['aspect_ratio'])
  self.assertNotEqual(default['final_size'],limited['final_size'])
  self.assertEqual('1440x1440',plan(aspect_ratio='1:1')['final_size'])
  self.assertEqual('992x992',plan(megapixels=1,aspect_ratio='1:1')['final_size'])
  with self.h.db(True) as db:
   db.execute("UPDATE assets SET info=json_set(info,'$.streams[0].side_data_list',json('[{\"rotation\":90}]')) WHERE id=?",(self.f.source,))
  self.assertEqual('1920x1080',plan()['final_size'])
 def test_facefix_selected_video_is_canvas_and_audio_not_a_guide(self):
  c=self.h.plan(dict(kind='facefix',machine='local',images=[self.f.image],sources=[self.f.source]))['jobs'][0]['config']
  self.assertEqual(self.f.source,c['options']['canvas_id']);self.assertEqual(self.f.source,c['source']['id'])
  self.assertNotIn(self.f.source,{r['id'] for r in c['refs']})
  c['_prepared_media']={'canvas_id':'canvas.mp4','mask_id':'mask.mp4'};root=Path(self.f.temp.name)
  args,_=native_job.command(c,root,root,False)
  refs=[args[i+1] for i,v in enumerate(args) if v=='--ref']
  self.assertFalse(any(self.h.asset(self.f.source)['blob'] in r for r in refs));self.assertIn('canvas.mp4',args)
  with self.assertRaises(ValueError):self.h.plan(dict(kind='facefix',machine='local',sources=[self.f.source],options={'canvas_id':self.f.image}))
 def test_deleted_native_reference_or_mask_cannot_be_used_in_new_draft(self):
  a=self.h.asset(self.f.source);self.h.asset_delete(a['id'],a['revision'])
  with self.assertRaises(ValueError):self.h.plan(dict(kind='facefix',machine='local',sources=[a['id']]))

if __name__=='__main__':unittest.main()
