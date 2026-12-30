"""Pack membership, frozen task inputs, browser framing and CLI round trips."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import zipfile

import test_tela_hub as fixtures
from tela_hub import bridge, cli, packs
from tela_hub.service import Service


class PackTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.HubTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.h=self.f.h
        self.service=Service(self.h)
        self.root=self.h.data/'template'
        self.root.mkdir()
        self.files=['headshot.png','turnaround.png','voice.wav','profile.txt','line.txt']
        for name in self.files:
            (self.root/name).write_bytes(name.encode())
        mock=patch('tela_hub.core.media_info',return_value=self.h.asset(self.f.source)['info'])
        mock.start()
        self.addCleanup(mock.stop)
        self.a=self.service.call('assets.import',dict(category='ref_char',path=str(self.root),name='女_小林'))
        self.key=self.a['id']

    def run_cli(self,*args,expected=0):
        out,err=io.StringIO(),io.StringIO()
        with patch.object(sys,'argv',['tela-hub','--data',str(self.h.data),*map(str,args)]), \
             contextlib.redirect_stdout(out),contextlib.redirect_stderr(err), \
             patch.object(cli,'call',side_effect=lambda data,port,op,args:self.service.call(op,args)):
            result=cli.main()
        self.assertEqual(expected,result,err.getvalue())
        return json.loads(err.getvalue() if result else out.getvalue())

    def plan(self,kind,**kw):
        return self.h.plan(dict({'machine':'local','images':[self.key],'kind':kind},**kw))['jobs']

    def test_roles_and_explicit_sound_override(self):
        head=packs.member(self.a,'headshot')['blob']
        voice=packs.member(self.a,'voice')['blob']
        for kind in ('facefix','facefix_pro'):
            c=self.plan(kind,sources=[self.f.source])[0]['config']
            self.assertEqual(head,c['images'][0]['blob'])
            self.assertNotIn(voice,[a['blob'] for a in c['asset_map'].values()])
            self.assertNotIn('profile.txt',c['prompt'])
        for kind in ('reference_video','multi_reference','native_long_video','talking_video'):
            c=self.plan(kind)[0]['config']
            self.assertEqual([head if kind=='talking_video' else self.a['blob'],voice],[r['blob'] for r in c['refs']])
            self.assertEqual(1,len(self.plan(kind,pack_voice=False)[0]['config']['refs']))
            self.assertEqual(self.f.voice,self.plan(kind,voices=[self.f.voice])[0]['config']['refs'][-1]['id'])
        self.assertEqual(1,len(self.plan('reference_video',options={'audio':'none'})[0]['config']['refs']))
        self.assertEqual('profile.txt',self.a['description'])
        self.assertEqual(1,len(self.h.assets('ref_voice')))

    def test_separate_voices_same_cover_and_no_cartesian_leak(self):
        (self.root/'voice.wav').write_bytes(b'other')
        other=self.service.call('assets.import',dict(category='ref_char',path=str(self.root)))
        jobs=self.plan('reference_video',images=[self.key,other['id']])
        self.assertEqual(2,len(jobs))
        for j,a in zip(jobs,[self.a,other]):
            self.assertEqual(packs.member(a,'voice')['blob'],j['config']['refs'][1]['blob'])

    def test_cli_copy_export_delete_and_bulk_hide(self):
        copied=self.run_cli('assets','copy',self.key,'--name','副本','--revision','1')
        self.assertNotEqual(self.key,copied['id'])
        self.assertEqual(self.a['info']['pack'],copied['info']['pack'])
        job=self.plan('reference_video')[0]
        self.run_cli('assets','delete',self.key,'--revision','1')
        with self.assertRaises(ValueError):self.plan('reference_video')
        self.assertEqual(job['config'],self.h.job(job['id'])['config'])
        target=self.h.data/'export.zip'
        self.run_cli('assets','read',copied['id'],'--output',target)
        self.run_cli('assets','read',copied['id'],'--output',target,expected=1)
        with zipfile.ZipFile(target) as z:
            self.assertEqual(set(self.files+['tela-pack.json']),set(z.namelist()))
            for name in self.files:self.assertEqual(name.encode(),z.read(name))
        self.service.call('assets.hide_many',dict(revisions={copied['id']:1}))
        self.assertEqual([self.f.character],[a['id'] for a in self.h.assets('ref_char')])
        for ref in job['config']['refs']:self.assertTrue((self.h.data/'blobs'/ref['blob']).exists())

    def test_object_and_invalid_pack(self):
        obj=self.run_cli('assets','pack',self.root/'headshot.png','--name','red car','--category','ref_objects')
        self.assertEqual(1,len(obj['info']['pack']['members']))
        self.assertEqual(obj['blob'],self.plan('reference_video',images=[obj['id']])[0]['config']['refs'][0]['blob'])
        with self.assertRaises(ValueError):self.plan('facefix',images=[obj['id']],sources=[self.f.source])
        for bad in (['voice.wav'],['headshot.png','headshot.png'],['headshot.png','missing']):
            with self.assertRaises(ValueError):
                packs.create(self.h,[self.root/x for x in bad],'ref_objects','bad')
        self.assertEqual(1,len(self.h.assets('ref_objects')))
        with self.assertRaises(ValueError):packs.copy_pack(self.h,self.key,9,'copy')
        for name in ('../x.txt','sub\\x.txt','CON','..','bad:stream','x.'):
            with self.assertRaises(ValueError):packs.checked_name(name)
        with self.assertRaises(ValueError):
            packs.unpack_upload(io.BytesIO(b'[{"name":"a.png","size":9}]\nabc'),self.root)

    def test_bridge_reuses_managed_pair(self):
        key='a'*20
        def fake(path,file=None):
            if file is None:return [dict(id=key,name='小林')]
            file.write_bytes(file.name.encode())
        with patch.object(bridge,'api',side_effect=fake):
            images,voices=bridge.cast(self.h,[key],True)
        self.assertEqual([self.key],images)
        self.assertEqual([self.key+'~voice'],voices)
        self.assertEqual(2,len(self.plan('multi_reference',images=images,voices=voices)[0]['config']['refs']))
        self.assertEqual(1,len(self.h.assets('ref_voice')))
