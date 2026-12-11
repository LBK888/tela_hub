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
