"""Loopback-only bridge. VAP owns its LLM, project files, credentials and UI."""
import http.client
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from .comfy_job import ROOT

PORT=int(os.environ.get('TELA_VAP_PORT','7865'))
URL=f'http://127.0.0.1:{PORT}'
_lock=threading.Lock()


def api(path, data=None, method=None, file=None):
    conn=http.client.HTTPConnection('127.0.0.1',PORT,timeout=3600 if path.endswith('/blueprint') else 30)
    try:
        conn.request(method or ('GET' if data is None else 'POST'),'/api/'+path,
                     None if data is None else json.dumps(data).encode(),{'Content-Type':'application/json'})
        res=conn.getresponse()
        if res.status!=200:raise ValueError('Vid Auto Prompt: '+res.read(1000).decode(errors='replace'))
        if file:
            with file.open('wb') as stream:
                while block:=res.read(1024*1024):stream.write(block)
            return
        return json.loads(res.read())
    except OSError as exc:
        raise ValueError(f'Vid Auto Prompt {URL}: {exc}') from exc
    finally:conn.close()


def connect(start=False):
    with _lock:
        try:projects=api('projects')
        except ValueError:
            if not start:raise
            python=ROOT/('.venv/Scripts/python.exe' if os.name=='nt' else '.venv/bin/python')
            if not python.is_file() or not (ROOT/'run.py').is_file():raise ValueError('Set TELA_VAP_HOME to the Vid Auto Prompt installation')
            proc=subprocess.Popen([str(python),'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(PORT)],
                                  cwd=ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                  creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),start_new_session=os.name!='nt')
            for _ in range(90):
                if proc.poll() is not None:raise ValueError('VAP startup failed. Check its installation or port')
                time.sleep(.5)
                try:
                    projects=api('projects')
                    break
                except ValueError:pass
            else:raise ValueError('VAP still starting. Reconnect later')
        if not isinstance(projects,list):raise ValueError('Unexpected VAP API response')
        return dict(url=URL,projects=[dict(id=x['id'],name=x['name']) for x in projects],characters=api('characters'))


def thumbnail(key):
    if not re.fullmatch('[a-f0-9]{20}',key):raise ValueError('Invalid character')
    with tempfile.TemporaryDirectory() as tmp:
        file=Path(tmp)/'head.jpg'
        api('characters/'+key+'/thumbnail?view=turnaround',file=file)
        return file.read_bytes()


def cast(h,ids,voice):
    if not ids:return [],[]
    from .agent import digest
    from .packs import member
    packs=[a for a in h.assets('ref_char') if member(a,'turnaround')]
    catalog={x['id']:x for x in api('characters')}
    images=[]
    voices=[]
    for key in ids:
        if key not in catalog or not re.fullmatch('[a-f0-9]{20}',key):raise ValueError('Invalid character')
        item=catalog[key]
        with tempfile.TemporaryDirectory(dir=h.data) as tmp:
            for file,category,output in [('turnaround.png','ref_char',images),('voice.wav','ref_voice',voices)]:
                if category=='ref_voice' and not voice:continue
                path=Path(tmp)/file
                api('characters/'+key+'/files/'+file,file=path)
                label=re.sub(r'[\\/:*?"<>|]','_',item['name'])[:100]
                if category=='ref_char':
                    blob=digest(path)+path.suffix
                    match=next((a for a in packs if a['blob']==blob and
                                label in (a['name'],a['name'].split('_',1)[-1])),None)
                    if match:
                        output.append(match['id'])
                        continue
                elif match and (member(match,'voice') or {}).get('blob')==digest(path)+path.suffix:
                    output.append(match['id']+'~voice')
                    continue
                asset=h.asset_import(path,category,label+'_'+key[:6]+path.suffix,original='vap:'+key,task_only=True)
                output.append(asset['id'])
    return images,voices


def storyboard(a,stories,checkpoint):
    if a.get('project'):
        if not re.fullmatch(r'[a-zA-Z0-9_-]+',a['project']):raise ValueError('Invalid project ID')
        project=api('projects/'+a['project'])
    else:
        project=api('projects',dict(name=a['name'],story='\n\n'.join(s['name']+'\n'+s['positive'] for s in stories)))
        pid=project['id']
        checkpoint(pid)
        path='projects/'+pid
        if a.get('characters'):api(path+'/characters',dict(ids=a['characters']))
        api(path+'/settings',dict(minimum_duration_seconds=int(a.get('duration',60)),
            segment_duration_seconds=int(a.get('segment',15)),aspect_ratio=a.get('aspect_ratio','9:16'),
            expansion_mode=a.get('expansion','strict'),create_dialogue=bool(a.get('dialogue')),
            dialogue_language=a.get('language','Chinese')),method='PATCH')
        project=api(path+'/blueprint',{})
    if project.get('blueprint_status') in ('needs_timing_review','stale'):
        raise ValueError('Review timing or stale segments in Vid Auto Prompt before importing')
    segments=project.get('segments',[])
    if not segments:raise ValueError('The project has no segments')
    blueprint=project.get('blueprint') or {}
    # Only send creative continuity fields to the VLM, never the project or file paths.
    canon={}
    for section,keys in [('continuity_bible',('global_visual_rules','characters','locations')),
                         ('sound_bible',('ambience','music','continuity'))]:
        values=blueprint.get(section) or {}
        for k in keys:
            if values.get(k):
                canon[k]=json.dumps(values[k],ensure_ascii=False)[:800]
    parts=[]
    for s in segments:
        prompt=(s.get('prompt') or '').strip()
        if not prompt:
            lines=[]
            for line in s.get('dialogue',[]):
                words=line.get('original_text') or line.get('spoken_text')
                if words:lines.append('('+line['speaker_id'].strip('()')+') <d>['+line['language']+'] '+words+'</d>')
            prompt='\n'.join([s.get('title',''),s.get('summary',''),json.dumps(s.get('shots',[]),ensure_ascii=False),*lines])
        parts.append(dict(name=s.get('title') or s['id'],positive=prompt,source='VAP '+project['id'],
                          seconds=s['duration_seconds'],negative='',canon=canon,
                          continuous=s.get('continuity_from_previous',True) is True))
    return parts
