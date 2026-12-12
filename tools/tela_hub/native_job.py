"""Typed native recipes shared by planning, preview and detached execution."""
from __future__ import annotations
import json,math,os,re,shutil,struct,sys,hashlib,copy
from pathlib import Path
from fractions import Fraction
import quiet_process as subprocess
try:
    from .catalog import TASKS,SAMPLERS
except ImportError:
    from catalog import TASKS,SAMPLERS

MODEL_NAMES={
 'image':('minimax_h3_image_pruned_int8_convrot.safetensors',),
 'fl2va':('minimax-h3-fl2va-nvfp4.safetensors','minimax_h3_fl2va_pruned_int8_convrot.safetensors','minimax-h3-fl2va-int4.safetensors'),
 'pi':('minimax_h3_fl2va_pruned_int8_convrot.safetensors',),
 'anyflow':('minimax-h3-ref2va-nvfp4.safetensors','minimax-h3-ref2va-int4.safetensors'),
 'viggle_swap':('viggle-remake-swap-nvfp4.safetensors','viggle_remake_swap_pruned_int8_convrot.safetensors','viggle-remake-swap-int4.safetensors'),
 'viggle_edit':('viggle-remake-edit-nvfp4.safetensors','viggle_remake_edit_pruned_int8_convrot.safetensors','viggle-remake-edit-int4.safetensors'),
}
SCALARS={'checkpoint','preset','text_encoder','video_vae','video_vae_decode','audio_vae','image_vae','dwd_adapter','sampler','steps','cfg','shift','audio',
 'window_frames','window_overlap','window_blend','window_rope','ref_cache','pins','knots','keyframe_until',
 'denoise','diff_diffusion','mask_feather','vram_budget','cuda_graph','ref_tokens','upscaler','spark'}
SPECIAL={'first_frame_id','last_frame_id','canvas_id','mask_id','refmods','shots','lora','quant',
 'concept','retention','dtype','max_seconds','bake_size','bake_frames','description','name','samplers','auto_mask','mask_prompt','sam3_threshold','mask_grow','mask_shrink','mask_chunk_frames'}
COMMON={'checkpoint','preset','text_encoder','video_vae','video_vae_decode','audio_vae','image_vae',
        'sampler','steps','cfg','shift','vram_budget','cuda_graph','ref_tokens','lora','quant','spark','refmods','ref_cache'}
VIDEO=COMMON|{'audio','window_frames','window_overlap','window_blend','window_rope'}
MODE_OPTIONS={
 'image':COMMON,
 'pi_video':VIDEO|{'dwd_adapter','first_frame_id','last_frame_id'},
 'keyframe_video':VIDEO|{'first_frame_id','last_frame_id'},
 'viggle_swap':VIDEO|{'pins','knots','keyframe_until'},
 'viggle_edit':VIDEO|{'pins','knots','keyframe_until'},
 **{kind:VIDEO|{'canvas_id','mask_id','denoise','diff_diffusion','mask_feather','auto_mask','mask_prompt',
                'sam3_threshold','mask_grow','mask_shrink','mask_chunk_frames'} for kind in ('inpaint','facefix')},
 'flow_sampler':VIDEO|{'samplers'},
 'storyboard':VIDEO|{'shots'},
 'refmod_build':{'concept','dtype','retention','max_seconds','mask_id','bake_size','bake_frames','description','name'},
 'upscale':{'upscaler','vram_budget','quant','cuda_graph'},
}

SULPHUR='Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors'
VIDEO_INT8='minimax_h3_video_vae_int8_convrot.safetensors'

def apply_model_policy(kind,machine,options):
    policy=machine.get('model_policy') or {}
    if not policy or kind in ('upscale','refmod_build') or TASKS[kind].get('adapter')=='maintenance':return options
    options=dict(options)
    if kind not in ('viggle_swap','viggle_edit'):
        options['checkpoint']=policy.get('checkpoint',SULPHUR)
        options['lora']=[x for x in options.get('lora',[]) if not any(bad in x.lower() for bad in ('lightx2v','turbo_fusion','turbo_8step'))] or ([] if kind=='anyflow_video' else ['none'])
        if kind=='image':options['image_vae']='none'
    options['video_vae']=policy.get('video_vae',VIDEO_INT8)
    options['video_vae_decode']=options['video_vae']
    quant={k:v for k,v in options.get('quant',{}).items() if k not in ('vae-video-enc','vae-video-dec')}
    quant.update({'vae-video-enc':'int8','vae-video-dec':'int8'});options['quant']=quant
    return options

def merged_options(kind,machine,explicit):
    result=dict(TASKS[kind]['defaults'])
    result.update(machine.get('model_profiles',{}).get(TASKS[kind].get('profile'),{}))
    result.update(explicit)
    if kind=='inpaint' and 'mask_prompt' in explicit:
        result.setdefault('auto_mask','sam3')
    if kind in ('facefix','inpaint') and (explicit.get('auto_mask')=='manual' or explicit.get('mask_id') and 'auto_mask' not in explicit):
        result.pop('auto_mask',None)
    return apply_model_policy(kind,machine,result)


def expand_requests(request):
    """Expand independent pairs before prompts and seeds freeze; keep inputs intact."""
    mode=TASKS[request['kind']].get('batch')
    if mode in ('face_video','per_file'):
        images=list(dict.fromkeys(request.get('images',[])))
        videos=list(dict.fromkeys(request.get('sources',[])))
        if mode=='per_file':
            pairs=[(i,None) for i in images]+[(None,v) for v in videos]
            if not pairs or len(pairs)>10000:raise ValueError('Select 1 to 10,000 files to upscale')
        else:
            if max(1,len(images))*max(1,len(videos))>10000:raise ValueError('A batch supports at most 10,000 pairs')
            pairs=((i,v) for v in videos or [None] for i in images or [None])
        for image,video in pairs:
            yield dict(request,images=[image] if image else [],sources=[video] if video else [])
        return
    if mode=='per_canvas' and 'canvas_ids' in request.get('options',{}):
        options=dict(request['options'])
        ids=options.pop('canvas_ids')
        if not isinstance(ids,list) or not ids or any(not isinstance(x,str) or not x for x in ids) or options.get('canvas_id'):
            raise ValueError('Supply canvas_ids as a nonempty list instead of canvas_id')
        if len(ids)>10000:raise ValueError('At most 10,000 canvases')
        for canvas in dict.fromkeys(ids):
            yield dict(request,options=dict(options,canvas_id=canvas))
        return
    if request['kind'] in ('keyframe_video','pi_video'):
        options=request.get('options',{})
        groups=[]
        for key in ('first_frame','last_frame'):
            scalar=options.get(key+'_id');plural=options.get(key+'_ids')
            if plural is not None and (not isinstance(plural,list) or any(not isinstance(x,str) or not x for x in plural)):
                raise ValueError(key+'_ids must be a list of asset IDs')
            if scalar and plural is not None:raise ValueError('Use either '+key+'_id or '+key+'_ids')
            groups.append(list(dict.fromkeys(plural if plural is not None else [scalar] if scalar else [])) or [None])
        first,last=groups
        if len(first)*len(last)>10000:raise ValueError('A batch supports at most 10,000 pairs')
        for start in first:
            for end in last:
                item=copy.deepcopy(request);target=item.setdefault('options',{})
                for key,value in (('first_frame',start),('last_frame',end)):
                    target.pop(key+'_ids',None);target.pop(key+'_id',None)
                    if value:target[key+'_id']=value
                yield item
        return
    if TASKS[request['kind']].get('batch')!='image_voice':
        yield request
        return
    images=list(dict.fromkeys(request.get('images',[]))) or [None]
    voices=list(dict.fromkeys(request.get('voices',[]))) or [None]
    if len(images)*len(voices)>10000:raise ValueError('A batch supports at most 10,000 pairs')
    audio=request.get('options',{}).get('audio')
    if audio=='selected' and voices==[None]:raise ValueError('Select an audio track to lock')
    if str(audio).startswith('asset:') and any(v and v!=audio[6:] for v in voices):
        raise ValueError('A fixed audio track must match the selected voice; use audio=selected for multiple tracks')
    for voice in voices:
        for image in images:
            item=copy.deepcopy(request)
            item['images']=[image] if image else []
            item['voices']=[voice] if voice else []
            if audio=='selected':item.setdefault('options',{})['audio']='asset:'+voice
            yield item

def validate_roles(kind,images,sources,voices):
    roles=TASKS[kind]['form']['roles']
    for name,assets in (('image',images),('source',sources),('voice',voices)):
        role=roles.get(name)
        if not role and assets:raise ValueError(kind+' does not use '+name+' references')
        if role and (not role['min']<=len(assets)<=role['max'] or any(a['category'] not in role['categories'] for a in assets)):
            raise ValueError(role['label']+': expected '+str(role['min'])+'..'+str(role['max'])+' matching assets')

def validate_shots(value,available=None):
    shots=value.get('shots') if isinstance(value,dict) else value
    if not isinstance(shots,list) or not shots:raise ValueError('shots must be a nonempty list')
    def visit(item):
        if isinstance(item,str) and item.startswith('asset:') and available is not None:
            if item[6:].partition(':')[0] not in available:raise ValueError('New storyboard assets require a new draft')
        elif isinstance(item,list):
            for child in item:visit(child)
        elif isinstance(item,dict):
            for child in item.values():visit(child)
    for shot in shots:
        if not isinstance(shot,dict):raise ValueError('Each shot must be an object')
        if 'frames' in shot and 'seconds' in shot:raise ValueError('Each shot accepts frames or seconds, not both')
        if not isinstance(shot.get('prompt'),str) or not shot['prompt'].strip():raise ValueError('Each shot requires a nonempty prompt')
        if 'seed' in shot and not 0<=int(shot['seed'])<2**32:raise ValueError('Invalid shot seed')
        visit(shot)

def version(text):
    m=re.search(r'(\d+)\.(\d+)\.(\d+)',str(text));return tuple(map(int,m.groups())) if m else (0,0,0)

def validate(kind,options,images,sources,voices,extras,frames):
    validate_roles(kind,images,sources,voices)
    if set(options)-SCALARS-SPECIAL:raise ValueError('Unknown native option(s): '+', '.join(sorted(set(options)-SCALARS-SPECIAL)))
    if set(options)-MODE_OPTIONS.get(kind,VIDEO):raise ValueError('Options do not apply to '+kind+': '+', '.join(sorted(set(options)-MODE_OPTIONS.get(kind,VIDEO))))
    if options.get('sampler','euler') not in SAMPLERS:raise ValueError('Unsupported sampler')
    if options.get('samplers') and any(x not in SAMPLERS for x in options['samplers']):raise ValueError('Unsupported sampler in comparison')
    for group in (images,sources,voices):
        if len(group)>(256 if kind=='refmod_build' else 16):raise ValueError('Too many references for '+kind)
    if kind=='refmod_build' and len(images+sources+voices)>256:raise ValueError('At most 256 RefMod inputs')
    if frames<1 or frames>14400:raise ValueError('frames must be 1..14400')
    if kind=='image' and sources:raise ValueError('Still-image generation does not accept guide videos')
    if options.get('upscaler') and kind!='upscale':raise ValueError('Use a separate Upscale task to preserve output geometry')
    if kind=='upscale' and set(options)-{'upscaler','vram_budget','quant','cuda_graph'}:raise ValueError('Upscale accepts only upscaler and resource/precision options')
    if kind=='refmod_build' and set(options)-{'concept','dtype','retention','max_seconds','mask_id','bake_size','bake_frames','description','name'}:raise ValueError('RefMod build accepts only bake options')
    if kind=='image' and set(options)&{'audio','window_frames','window_overlap','window_blend','window_rope','dwd_adapter'}:raise ValueError('Image generation does not use audio, windows or DWD')
    if str(options.get('audio','')).startswith('asset:') and len(voices)>1:raise ValueError('A locked soundtrack cannot be combined with extra voice references')
    if options.get('audio')=='forced' and (voices or not(sources or options.get('canvas_id'))):raise ValueError('Original video audio requires a video source and no extra voice references')
    if frames==1 and kind not in ('refmod_build','upscale') and voices:raise ValueError('Still-image editing does not use voice references')
    if kind in ('multi_reference','reference_cache') and not images+sources+voices:raise ValueError('Select at least one reference')
    if len(voices)>1 and options.get('audio')=='forced':raise ValueError('Multiple voice references require generated audio')
    if kind in ('viggle_swap','viggle_edit') and (len(sources)!=1 or not images):raise ValueError('Viggle requires one guide video and at least one reference image')
    if kind=='keyframe_video' and not(options.get('first_frame_id') or options.get('last_frame_id')):raise ValueError('Select a first and/or last frame')
    if kind in ('inpaint','facefix') and not(options.get('canvas_id') and (options.get('mask_id') or options.get('auto_mask')=='sam3')):raise ValueError('Canvas and manual mask or SAM3 automatic mask are required')
    if options.get('auto_mask'):
        if options['auto_mask']!='sam3' or options.get('mask_id'):raise ValueError('Choose SAM3 automatic mask or a manual mask, not both')
        prompt=options.get('mask_prompt','face' if kind=='facefix' else '')
        if not isinstance(prompt,str) or not prompt.strip():raise ValueError('SAM3 target text must not be empty')
        options['mask_prompt']=prompt.strip()
        if not 0<float(options.get('sam3_threshold',.5))<1:raise ValueError('SAM3 threshold must be between 0 and 1')
        if not 1<=int(options.get('mask_chunk_frames',120))<=240:raise ValueError('SAM3 chunk frames must be 1..240')
        if any(not 0<=int(options.get(k,0))<=128 for k in ('mask_grow','mask_shrink')):raise ValueError('Mask cleanup pixels must be 0..128')
    if kind=='facefix' and (options.get('pins') or options.get('first_frame_id') or options.get('last_frame_id')):raise ValueError('FaceFix cannot be combined with frame pins')
    if kind=='refmod_build' and not images+sources+voices:raise ValueError('RefMod build needs reference media')
    if kind=='refmod_build' and 'name' in options:
        label=options['name']
        if not isinstance(label,str) or not label.strip() or len(label)>180 or any(c in label for c in '<>:"/\\|?*') or any(ord(c)<32 for c in label):raise ValueError('Invalid RefMod name')
    if kind=='refmod_render' and not options.get('refmods'):raise ValueError('Select at least one RefMod')
    if kind=='storyboard' and not options.get('shots'):raise ValueError('Provide an ordered shots array')
    if kind=='upscale' and len(images)+len(sources)!=1:raise ValueError('Select one image or one video to upscale')
    if not 0<float(options.get('denoise',1))<=1:raise ValueError('denoise must be greater than 0 and at most 1')
    if options.get('dwd_adapter') and float(options.get('cfg',1))>1:raise ValueError('DWD requires cfg=1')
    if options.get('dwd_adapter') and any(q in str(options.get('checkpoint','')).lower() for q in ('nvfp4','int4','w4a8')):raise ValueError('DWD folding requires an INT8/BF16 FL2VA base; install the pi-H3 compatible base model')
    if options.get('dwd_adapter') and options.get('window_frames'):raise ValueError('DWD cannot use native windowing')
    if options.get('shots'):
        validate_shots(options['shots'])
    if kind=='native_long_video' and options.get('ref_cache','off')!='off':raise ValueError('Native windowing cannot use reference cache')
    if options.get('window_frames'):
        if float(options.get('cfg',1))!=1:raise ValueError('Native windowing requires cfg=1')
        if options.get('ref_cache','off')!='off':raise ValueError('Native windowing cannot use reference cache')
        w=int(options['window_frames']);o=int(options.get('window_overlap',0))
        if not 5<=w<=frames or not 0<=o<w:raise ValueError('Invalid window size/overlap')
        blend=str(options.get('window_blend','average')).split(':')[0]
        if options.get('sampler','euler') in ('res_multistep','er_sde','dpmpp_2m','dpmpp_2m_sde','dpmpp_3m_sde') and blend!='pin':raise ValueError('History samplers require pin window blending')

def requirements(kind,options,machine):
    known=machine.get('health',{}).get('checks',{}).get('tela',{}).get('detail','') if machine.get('health') else machine.get('engine_version','')
    v=version(known);minimum=TASKS[kind].get('minimum')
    if minimum and v!=(0,0,0) and v<version(minimum):raise ValueError(f'{kind} requires Tela >= {minimum}; update this machine first')
    if (options.get('sampler')=='res_2s' or 'res_2s' in options.get('samplers',[])) and v!=(0,0,0) and v<(0,5,19):raise ValueError('res_2s requires Tela >= 0.5.19')

def model(name,machine):
    path=Path(name).expanduser()
    if path.is_file():return str(path.resolve())
    roots=[Path(p) for p in machine.get('env',{}).get('TELA_MODELS','').split(os.pathsep) if p]
    roots += [Path(machine.get('comfy_root',''))/'models',Path.home()/'.tela/models']
    for root in roots:
        for category in ('diffusion_models','checkpoints','loras','vae','text_encoders','refmods',''):
            candidate=root/category/name
            if candidate.is_file():return str(candidate.resolve())
    raise ValueError('Missing model: '+name+'. Set an installed model path in task options or machine model_profiles.')

def resolve_profile(config):
    kind=config['kind'];options=dict(config['options']);m=config['machine']
    profile=TASKS[kind].get('profile');profiles=m.get('model_profiles',{})
    for key,value in profiles.get(profile,{}).items():options.setdefault(key,value)
    if profile in MODEL_NAMES and 'checkpoint' not in options:
        for candidate in MODEL_NAMES[profile]:
            try:options['checkpoint']=model(candidate,m);break
            except ValueError:pass
        else:raise ValueError('Missing '+profile+' checkpoint; configure model_profiles or task checkpoint')
    if profile in ('viggle_swap','viggle_edit'):options.setdefault('preset','viggle-remake')
    if profile=='anyflow':
        # Preset and explicit LoRAs append in Tela; adding both duplicates the basis head.
        if not options.get('lora'):options['lora']=[model('anyflow2_h3_ref2va_33b_4step_bf16.safetensors',m)+':1:branch']
        options.setdefault('spark','on')
    if profile=='pi' and not(options.get('checkpoint') and options.get('dwd_adapter')):raise ValueError('pi-H3 requires a matching FL2VA checkpoint and dwd_adapter')
    # Never stack a new distiller on a user preset with already fused turbo weights.
    if profile in ('image','fl2va','pi'):
        options.setdefault('lora',['none'])
    return apply_model_policy(kind,m,options)

def command(config,base,folder,resolve_models=True):
    kind=config['kind'];m=config['machine'];o=resolve_profile(config) if resolve_models else dict(config['options'])
    def asset(key):return str(base/'blobs'/config['asset_map'][key]['blob'])
    ext=config['output_ext'];output=folder/('native.pending.'+ext)
    if kind=='refmod_build':
        from_model=m.get('env',{}).get('TELA_MODELS','').split(os.pathsep)[0]
        args=[m['tela'],'refmod']
        if from_model:args+=['--models',from_model]
        if m.get('model_policy'):
            vae=m['model_policy'].get('video_vae',VIDEO_INT8)
            if resolve_models:vae=model(vae,m)
            args+=['--video-vae',vae,'--video-vae-decode',vae,'--quant','vae-video-enc=int8']
        for item in config['refs']:args += ['--ref',asset(item['id'])+((':'+item['size']) if item.get('size') else '')]
        args += ['--concept',str(o.get('concept','character')),'--dtype',str(o.get('dtype','f16')),'-o',str(output)]
        if o.get('mask_id'):args+=['--mask',asset(o['mask_id'])]
        for key,flag in (('bake_size','size'),('bake_frames','frames'),('description','description'),('name','name')):
            if key in o:args+=['--'+flag,str(o[key])]
        for k in ('retention','max_seconds'):
            if k in o:args += ['--'+k.replace('_','-'),str(o[k])]
        return args,output
    args=[m['tela'],'render']
    if kind=='upscale':
        args += ['-i',asset(config['refs'][0]['id']),'--upscaler',str(o.get('upscaler','relayvsr')),'-o',str(output)]
        for key in ('vram_budget','cuda_graph'):
            if key in o:args+=['--'+key.replace('_','-'),str(o[key])]
        for key,value in o.get('quant',{}).items():args+=['--quant',key+'='+str(value)]
        args+=['--seed',str(config['seed'])]
        return args,output
    if 'preset' in o:args += ['--preset',str(o['preset'])]
    elif not TASKS[kind].get('profile'):args += ['--preset',m['preset']]
    if TASKS[kind].get('profile'):
        # Reuse encoders/codecs, while discarding model-specific sampler/LoRA settings.
        preset=Path(m['preset'])
        if preset.is_file():
            for line in preset.read_text(encoding='utf-8-sig').splitlines():
                if '=' in line and not line.lstrip().startswith('#'):
                    k,v=line.split('=',1)
                    if k.strip() in ('text-encoder','video-vae','video-vae-decode','audio-vae') and k.strip().replace('-','_') not in o:args += ['--'+k.strip(),v.strip()]
    args += ['--size',config['size'],'--frames',str(config['frames']),'--seed',str(config['seed']),'-o',str(output)]
    if not o.get('shots'):args += ['--prompt','@'+str(folder/'prompt.txt')]
    skip=set()
    if kind=='keyframe_video':skip={o.get('first_frame_id'),o.get('last_frame_id')}
    if str(o.get('audio','')).startswith('asset:'):skip.add(o['audio'][6:])
    for item in config['refs']:
        if item['id'] not in skip:args += ['--ref',asset(item['id'])+((':'+item['size']) if item.get('size') else '')]
    for key,flag in (('first_frame_id','first-frame'),('last_frame_id','last-frame'),('canvas_id','canvas'),('mask_id','mask')):
        value=config.get('_prepared_media',{}).get(key)
        if o.get(key) or value:
            value=value or asset(o[key])
            if key=='mask_id':value+=':feather='+str(int(o.get('mask_feather',12)))
            args += ['--'+flag,value]
    for key in sorted(SCALARS-{'preset','mask_feather'}):
        if key in o:
            value=o[key]
            if key in ('checkpoint','text_encoder','video_vae','video_vae_decode','audio_vae','dwd_adapter') and resolve_models:value=model(str(value),m)
            if key=='audio' and str(value).startswith('asset:'):value=asset(str(value)[6:])
            elif key=='audio' and value=='forced' and o.get('canvas_id'):value=asset(o['canvas_id'])
            args += ['--'+key.replace('_','-'),str(value)]
    for item in o.get('refmods',[]):args += ['--refmod',asset(item)]
    for item in o.get('lora',[]):args += ['--lora',str(item)]
    for key,value in o.get('quant',{}).items():args += ['--quant',str(key)+'='+str(value)]
    if kind=='facefix':args.append('--facefix')
    if o.get('shots'):
        def refs(value):
            if isinstance(value,str) and value.startswith('asset:'):
                key,separator,suffix=value[6:].partition(':')
                return asset(key)+(separator+suffix if separator else '')
            if isinstance(value,list):return [refs(x) for x in value]
            if isinstance(value,dict):return {k:refs(v) for k,v in value.items()}
            return value
        (folder/'shots.json').write_text(json.dumps(refs(o['shots']),ensure_ascii=False),encoding='utf-8')
        args += ['--shots','@'+str(folder/'shots.json')]
    return args,output

def verify(path,ext):
    if not path.is_file() or path.stat().st_size==0:raise ValueError('Native command did not produce an artifact')
    if ext=='safetensors':
        with path.open('rb') as f:
            size=struct.unpack('<Q',f.read(8))[0]
            if size>16<<20:raise ValueError('Invalid Safetensors header')
            json.loads(f.read(size))
    else:
        subprocess.run(['ffmpeg','-nostdin','-v','error','-threads','1','-i',str(path),'-f','null','-'],capture_output=True,check=True)

def finish(config,folder,pending):
    ext=config['output_ext'];output=folder/('output.'+ext)
    verify(pending,ext)
    if config.get('final_size')!=config.get('size') and ext in ('png','mp4') and config['kind']!='upscale':
        w,h=map(int,config['final_size'].split('x'));native=tuple(map(int,config['size'].split('x')))
        x=(native[0]-w)//2;y=(native[1]-h)//2
        args=['ffmpeg','-nostdin','-v','error','-y','-threads','1','-i',str(pending),'-filter_threads','1','-vf',f'crop={w}:{h}:{x}:{y}']
        if ext=='mp4':args+=['-c:v','libx264','-threads','1','-preset','veryfast','-crf','18','-c:a','copy','-movflags','+faststart']
        args += [str(output)];subprocess.run(args,capture_output=True,check=True)
    else:os.replace(pending,output)
    verify(output,ext)
    return output


def tracked_process(args,folder):
    from long_render import atomic_json
    try:from .agent import process_stamp
    except ImportError:from agent import process_stamp
    with subprocess.Popen(args,stdout=sys.stdout,stderr=sys.stderr) as child:
        atomic_json(folder/'native-child.json',{'pid':child.pid,'pid_stamp':process_stamp(child.pid)})
        code=child.wait()
        if code:raise subprocess.CalledProcessError(code,args)


def prepare_canvas(config,base,folder):
    if config['kind'] not in ('inpaint','facefix'):return
    from batch_render import display_ratio,IMAGES
    o=config['options'];mapping=config['asset_map']
    canvas=base/'blobs'/mapping[o['canvas_id']]['blob']
    info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(canvas)]))
    stream=next(s for s in info['streams'] if s['codec_type']=='video')
    ratio=display_ratio(info);ch=int(stream['height']);cw=round(ch*ratio)
    nw,nh=map(int,config['size'].split('x'));fw,fh=map(int,config['final_size'].split('x'))
    px,py=(nw-fw)//2,(nh-fh)//2
    prepared={}
    for key,label in (('canvas_id','canvas'),('mask_id','mask')):
        if key=='mask_id' and o.get('auto_mask')=='sam3':continue
        source=base/'blobs'/mapping[o[key]]['blob']
        video=source.suffix.lower() not in IMAGES
        extension='.mp4' if video else '.png'
        output=folder/(label+'.prepared'+extension);pending=folder/(label+'.preparing'+extension)
        prefix=f'scale={cw}:{ch}:flags=neighbor,setsar=1' if label=='mask' else 'scale=iw*sar:ih,setsar=1'
        flags='neighbor' if label=='mask' else 'lanczos'
        vf=prefix+f',scale={fw}:{fh}:force_original_aspect_ratio=increase:flags={flags},crop={fw}:{fh},pad={nw}:{nh}:{px}:{py}:color=black,setsar=1'
        if label=='mask':vf+=',format=gray'
        args=['ffmpeg','-nostdin','-v','error','-y','-threads','1','-filter_threads','1','-i',str(source),'-map','0:v:0','-an','-vf',vf]
        if video:
            args[-1]+=',tpad=stop_mode=clone:stop_duration=1'
            args+=['-r','24','-frames:v',str(config['frames']),'-c:v','libx264','-threads','1','-preset','veryfast','-crf','0','-pix_fmt','yuv420p']
        else:args+=['-frames:v','1']
        subprocess.run(args+[str(pending)],check=True)
        os.replace(pending,output);prepared[key]=str(output)
    if o.get('auto_mask')=='sam3':
        m=config['machine'];mask=folder/('mask.prepared.png' if Path(prepared['canvas_id']).suffix=='.png' else 'mask.prepared.mp4')
        sam_model=model('sam3.1_multiplex_fp16.safetensors',m)
        args=[m['vlm_python'],str(Path(__file__).with_name('sam3_mask.py')),'--source',prepared['canvas_id'],'--output',str(mask),
              '--comfy-root',m['comfy_root'],'--model',sam_model,'--prompt',o.get('mask_prompt','face'),'--threshold',str(o.get('sam3_threshold',.5)),
              '--chunk-frames',str(o.get('mask_chunk_frames',120)),'--grow',str(o.get('mask_grow',16 if config['kind']=='facefix' else 0)),'--shrink',str(o.get('mask_shrink',12 if config['kind']=='facefix' else 0))]
        print('Generating mask with SAM3.1 before loading H3',flush=True)
        tracked_process(args,folder);prepared['mask_id']=str(mask)
    config['_prepared_media']=prepared
    print('Canvas/mask share cover crop '+str(fw)+'x'+str(fh)+' and padding '+str(px)+','+str(py),flush=True)


def main():
    import argparse
    from long_render import atomic_json
    parser=argparse.ArgumentParser();parser.add_argument('config',type=Path);parser.add_argument('base',type=Path);parser.add_argument('folder',type=Path)
    args=parser.parse_args();config=json.loads(args.config.read_text(encoding='utf-8'))
    prepare_canvas(config,args.base,args.folder)
    command_line,pending=command(config,args.base,args.folder)
    if pending.exists():os.replace(pending,pending.with_name('uncommitted.'+str(os.getpid())+'.'+pending.name))
    print(json.dumps(command_line,ensure_ascii=False),flush=True)
    tracked_process(command_line,args.folder)
    output=finish(config,args.folder,pending)
    with output.open('rb') as stream:checksum=hashlib.file_digest(stream,'sha256').hexdigest()
    atomic_json(args.folder/'native-state.json',{'sha256':checksum,'bytes':output.stat().st_size})


if __name__=='__main__':main()
