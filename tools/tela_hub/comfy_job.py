"""Freeze a trusted local API workflow, execute on loopback of the selected renderer."""
import http.client
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import time
from urllib.parse import urlencode, quote
import uuid

ROOT=Path(os.environ.get('TELA_VAP_HOME','G:/vid_auto_prompt'))
WORKFLOWS=Path(os.environ.get('TELA_COMFY_WORKFLOWS',ROOT/'workflow_templates'))


def workflow(path):
    graph=json.loads(path.read_text('utf-8-sig'))
    if not graph or not isinstance(graph,dict) or not all(isinstance(n,dict) and 'class_type' in n and 'inputs' in n for n in graph.values()):
        raise ValueError('Expected ComfyUI API JSON')
    tokens=set(re.findall(r'\[\[([A-Za-z0-9_]+)\]\]',json.dumps(graph)))
    if not {'PROMPT','OUTPUT_PREFIX','SEED','WIDTH','HEIGHT','DURATION'}<=tokens:
        raise ValueError('Missing workflow placeholders')
    scale=1
    modes=set()
    passes=0
    for node in graph.values():
        kind=node['class_type']
        args=node['inputs']
        if 'LatentUpscale' in kind and args.get('size_mode')=='scale_by':scale=float(args['scale_by'])
        if kind=='SamplerCustomAdvanced':passes+=1
        if 'audio_mode' in args:modes.add(args['audio_mode'])
    if not 1<=scale<=8:raise ValueError('Invalid workflow scale')
    return dict(name=path.name,graph=graph,slots=sorted(tokens),scale=scale,passes=passes,audio=sorted(modes))


def available():
    result=[]
    for p in sorted(WORKFLOWS.glob('*.json')):
        if p.is_symlink():continue
        try:w=workflow(p)
        except (ValueError,KeyError,TypeError):continue
        w.pop('graph')
        result.append(w)
    return result


def selected(option):
    name=option['name']
    if name not in {x.name for x in WORKFLOWS.glob('*.json') if not x.is_symlink()}:
        raise ValueError('Unknown ComfyUI workflow')
    w=workflow(WORKFLOWS/name)
    if option.get('gb10') is True:
        if w['scale']!=1.4 or w['passes']!=2:
            raise ValueError('GB10 variant requires the H3 1.4x two-pass template')
        graph=w['graph']
        bypass={key:n['inputs']['conditioning'] for key,n in graph.items()
                if n['class_type']=='MiniMaxH3SemanticBridgeApplyT8'}
        for key,n in list(graph.items()):
            if key in bypass or n['class_type']=='MiniMaxH3SemanticBridgeConfigT8':
                del graph[key]
                continue
            if n['class_type']=='MiniMaxH3LearnedLatentUpscaleT8Advanced':
                n['inputs']['model_name']='minimax_h3_latent_upscaler_3d_fp16.safetensors'
            for field,link in n['inputs'].items():
                if isinstance(link,list) and len(link)==2 and isinstance(link[0],str) and link[0] in bypass and link[1]==0:
                    n['inputs'][field]=bypass[link[0]]
        w['name']='GB10 · FP16 · no Semantic Bridge · '+name
    return w


def check(h,a):
    from .transport import Transport
    w=selected(a)
    transport=Transport(h.machine(a['machine']),h.data)
    transport.deploy()
    return transport.rpc(dict(action='comfy_check',graph=w['graph'],port=int(a.get('port',8188))))


def bind(c,option,seconds):
    if c['kind'] not in ('multi_reference','reference_video','talking_video','pi_video','keyframe_video'):
        raise ValueError('ComfyUI requires a compatible video task')
    if c['options'].get('audio','generate')!='generate':
        raise ValueError('This workflow controls audio. Select generated audio or use Tela for a locked track')
    w=selected(option)
    slots=set(w['slots'])
    o=c['options']
    labels={}
    groups={'ref_char':'IMG','ref_objects':'IMG','ref_pics':'IMG','ref_vids':'VID','ref_voice':'AUD'}
    for ref in c['refs']:
        key=ref['id']
        tag='REF_'+groups[c['asset_map'][key]['category']]
        labels[tag+str(sum(s.startswith(tag) for s in labels))]=key
    for field in ('first_frame','last_frame'):
        if o.get(field+'_id'):labels[field.upper()]=o[field+'_id']
    if 'Drive_AUD' in slots and 'REF_AUD0' in labels:labels['Drive_AUD']=labels['REF_AUD0']
    required=slots-{'PROMPT','OUTPUT_PREFIX','SEED','WIDTH','HEIGHT','DURATION','TASK_TYPE','NEGATIVE_PROMPT','ASPECT_RATIO'}
    if required!=set(labels):
        raise ValueError('Workflow media mismatch. Required '+str(sorted(required))+' provided '+str(sorted(labels)))
    width,height=map(int,c['final_size'].split('x'))
    low=[max(32,round(x/w['scale']/32)*32) for x in (width,height)]
    port=int(option.get('port',8188))
    if not 1<=port<=65535:raise ValueError('Invalid ComfyUI port')
    task=('FL2VA' if 'FIRST_FRAME' in slots and 'LAST_FRAME' in slots else
          'I2VA' if 'FIRST_FRAME' in slots else 'L2VA' if 'LAST_FRAME' in slots else 'Ref2VA' if labels else 'T2VA')
    w.update(labels=labels,gb10=bool(option.get("gb10")),port=port,low=low,task=task,seconds=float(seconds))
    c['comfy']=w


def fill(value,values):
    if isinstance(value,list):return [fill(x,values) for x in value]
    if isinstance(value,dict):return {k:fill(v,values) for k,v in value.items()}
    if isinstance(value,str) and '[[' in value:
        if not re.fullmatch(r'\[\[\w+\]\]',value):raise ValueError('Use whole-value placeholders')
        return values[value[2:-2]]
    return value


def request(port,path,data=None,upload=None,download=None):
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=120)
    try:
        if upload:
            boundary=uuid.uuid4().hex
            filename=uuid.uuid4().hex+upload.suffix
            start=(f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{filename}"\r\n'
                   f'Content-Type: {mimetypes.guess_type(filename)[0] or "application/octet-stream"}\r\n\r\n').encode()
            end=f'\r\n--{boundary}--\r\n'.encode()
            conn.putrequest('POST',path)
            conn.putheader('Content-Type','multipart/form-data; boundary='+boundary)
            conn.putheader('Content-Length',str(len(start)+upload.stat().st_size+len(end)))
            conn.endheaders()
            conn.send(start)
            with upload.open('rb') as f:
                while chunk:=f.read(1024*1024):conn.send(chunk)
            conn.send(end)
        else:
            conn.request('POST' if data is not None else 'GET',path,None if data is None else json.dumps(data).encode(),
                         {'Content-Type':'application/json'})
        r=conn.getresponse()
        if r.status!=200:raise ValueError(f'ComfyUI {r.status}: '+r.read(1500).decode(errors='replace'))
        if download:
            with download.open('wb') as f:shutil.copyfileobj(r,f)
        else:return json.loads(r.read())
    finally:conn.close()


def resolve_nodes(graph, nodes):
    """Recognize path separators across hosts, without changing the model name."""
    missing={n['class_type'] for n in graph.values()}-set(nodes)
    if missing:raise ValueError('ComfyUI missing nodes: '+', '.join(sorted(missing)))
    unavailable=set()
    for node in graph.values():
        spec=nodes[node['class_type']].get('input',{})
        for field,schema in {**spec.get('required',{}),**spec.get('optional',{})}.items():
            value=node['inputs'].get(field)
            if not isinstance(value,str) or not value.endswith(('.safetensors','.gguf','.ckpt','.pt','.pth')):continue
            choices=schema[0] if isinstance(schema[0],list) else (
                schema[1].get('options') if len(schema)>1 and isinstance(schema[1],dict) else None)
            if choices is None or value in choices:continue
            matches=[v for v in choices if isinstance(v,str) and v.replace('\\','/')==value.replace('\\','/')]
            if len(matches)==1:node['inputs'][field]=matches[0]
            else:unavailable.add(value)
    if unavailable:raise ValueError('ComfyUI missing models: '+', '.join(sorted(unavailable)))


def run(config,base,folder):
    try:from .agent import atomic,read
    except ImportError:from agent import atomic,read
    w=config['comfy']
    port=w['port']
    receipt=folder/'comfy-request.json'
    previous=read(receipt,{})
    if previous.get('pending'):
        raise RuntimeError('Unconfirmed ComfyUI submission. Check ComfyUI history before resubmitting')
    pid=previous.get('prompt_id')
    if not pid:
        nodes=request(port,'/object_info')
        resolve_nodes(w['graph'],nodes)
        values=dict(PROMPT=config['prompt'],SEED=config['seed'],DURATION=w['seconds'],WIDTH=w['low'][0],
                    HEIGHT=w['low'][1],TASK_TYPE=w['task'],OUTPUT_PREFIX='TelaHub/'+folder.name,
                    NEGATIVE_PROMPT=config.get('story_ref',{}).get('negative',''),ASPECT_RATIO=config['aspect_ratio'])
        uploaded={}
        for slot,key in w['labels'].items():
            if key not in uploaded:
                info=request(port,'/upload/image',upload=base/'blobs'/config['asset_map'][key]['blob'])
                uploaded[key]='/'.join(filter(None,[info.get('subfolder'),info['name']]))
            values[slot]=uploaded[key]
        graph=fill(w['graph'],values)
        if (folder/'cancel').exists():raise InterruptedError('Cancelled before submission')
        atomic(receipt,dict(pending=True))
        try:
            payload=request(port,'/prompt',dict(prompt=graph,client_id=folder.name))
        except ValueError as exc:
            if str(exc).startswith('ComfyUI 400:'):atomic(receipt,dict(rejected=True))
            raise
        pid=payload['prompt_id']
        atomic(receipt,dict(prompt_id=pid))
    print('ComfyUI prompt',pid,flush=True)
    # Never issue a server-wide interrupt. Keep the reservation until our prompt is terminal.
    while True:
        try:
            if (folder/'cancel').exists():
                try:
                    reply=request(port,'/api/jobs/'+quote(pid,safe='')+'/cancel',{})
                except ValueError as exc:
                    if not str(exc).startswith(('ComfyUI 404:', 'ComfyUI 405:')):raise
                else:
                    if reply.get('cancelled'):
                        queue=request(port,'/queue')
                        if not any(item[1]==pid for k in ('queue_running','queue_pending') for item in queue[k]):
                            raise InterruptedError('Cancelled ComfyUI job '+pid)
            history=request(port,'/history/'+quote(pid,safe='')).get(pid)
        except InterruptedError:
            raise
        except (OSError,http.client.HTTPException,ValueError) as exc:
            print('Waiting for ComfyUI history:',exc,flush=True)
            time.sleep(10)
            continue
        if history:break
        time.sleep(3)
    if history.get('status',{}).get('status_str')=='error':
        atomic(receipt,dict(failed=pid))
        raise RuntimeError('ComfyUI execution failed: '+str(history['status'].get('messages',[]))[-1200:])
    files=[f for output in history.get('outputs',{}).values() for kind in ('gifs','videos','images')
           for f in output.get(kind,[]) if isinstance(f,dict) and f.get('type')=='output'
           and f.get('filename','').lower().endswith('.mp4')]
    if not files:raise RuntimeError('No saved MP4 in ComfyUI history for '+pid)
    pending=folder/'comfy.pending.mp4'
    request(port,'/view?'+urlencode({k:files[-1].get(k,'') for k in ('filename','subfolder','type')}),download=pending)
    return pending
