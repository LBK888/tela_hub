"""Typed native recipes shared by planning, preview and detached execution."""
from __future__ import annotations
import json,math,os,re,shutil,struct,sys,hashlib,copy
from pathlib import Path
from fractions import Fraction
import quiet_process as subprocess
try:
    from .catalog import TASKS,SAMPLERS,LATENT_FIELDS
    from . import latent
except ImportError:
    from catalog import TASKS,SAMPLERS,LATENT_FIELDS
    import latent

MODEL_NAMES={
 'image':('minimax_h3_image_pruned_int8_convrot.safetensors',),
 'fl2va':('minimax-h3-fl2va-nvfp4.safetensors','minimax_h3_fl2va_pruned_int8_convrot.safetensors','minimax-h3-fl2va-int4.safetensors'),
 'pi':('minimax_h3_fl2va_pruned_int8_convrot.safetensors',),
 'anyflow':('minimax-h3-ref2va-nvfp4.safetensors','minimax-h3-ref2va-int4.safetensors'),
 'viggle_swap':('viggle-remake-swap-nvfp4.safetensors','viggle_remake_swap_pruned_int8_convrot.safetensors','viggle-remake-swap-int4.safetensors'),
 'viggle_edit':('viggle-remake-edit-nvfp4.safetensors','viggle_remake_edit_pruned_int8_convrot.safetensors','viggle-remake-edit-int4.safetensors'),
}
IDEO={'ideogram','ideogram_edit'}
IDEO_KEYS={'checkpoint','text_encoder','vae','steps','vram_budget','lora','quant','cuda_graph'}
SCALARS={'vae','snapback','spectral','checkpoint','preset','text_encoder','video_vae','video_vae_decode','audio_vae','image_vae','dwd_adapter','sampler','steps','cfg','shift','audio',
 'window_frames','window_overlap','window_blend','window_rope','ref_cache','pins','knots','keyframe_until',
 'denoise','diff_diffusion','mask_feather','vram_budget','cuda_graph','ref_tokens','upscaler','spark'}
SPECIAL={'control_strength','control_start','control_end','anchor_frames','anchor_audio','soft_anchor','first_frame_id','last_frame_id','canvas_id','mask_id','refmods','shots','lora','quant',
 'concept','retention','dtype','max_seconds','bake_size','bake_frames','description','name','samplers','auto_mask','mask_prompt','sam3_threshold','mask_grow','mask_shrink','mask_chunk_frames'}
COMMON={'spectral','checkpoint','preset','text_encoder','video_vae','video_vae_decode','audio_vae','image_vae',
        'sampler','steps','cfg','shift','vram_budget','cuda_graph','ref_tokens','lora','quant','spark','refmods','ref_cache'}
VIDEO=COMMON|{'audio','window_frames','window_overlap','window_blend','window_rope'}
PRO={'max_face_px','tracking_id','face_target','crop_mp','crop_scale','blend_px','face_vae','split_scenes','vosr2','preview_only'}
SPECIAL.update(PRO|{'designer'})
MODE_OPTIONS={
 'facefix_pro':PRO|{'audio','canvas_id','mask_prompt','sam3_threshold','denoise','checkpoint','preset','text_encoder',
                    'video_vae','video_vae_decode','cfg','lora','quant','spark','vram_budget','steps'},
 'ideogram':IDEO_KEYS,
 'ideogram_edit':IDEO_KEYS|{'snapback'},
 'controlnet':COMMON|{'audio','control_strength','control_start','control_end'},
 'dub':COMMON|{'audio'},
 'extend':COMMON|{'audio','anchor_frames','anchor_audio','soft_anchor'},
 'image':COMMON,
 'image_edit':COMMON,
 'character_designer':(COMMON-{'refmods'})|{'designer'},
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

MODE_OPTIONS['latent_decode']={'vram_budget'}
for _kind,_fields in LATENT_FIELDS.items():
    SPECIAL.update(_fields)
    MODE_OPTIONS[_kind]=MODE_OPTIONS.get(_kind,VIDEO)|set(_fields)

SULPHUR='Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors'
VIDEO_INT8='minimax_h3_video_vae_int8_convrot.safetensors'

def task_profile(machine,profile):
    settings=machine.get('model_profiles',{}).get(profile,{})
    # Older installations copied the machine's video preset into the image profile.
    policy=machine.get('model_policy') or {}
    if profile=='image' and policy and settings.get('checkpoint')==policy.get('checkpoint',SULPHUR):
        return {}
    return settings

def apply_model_policy(kind,machine,options):
    policy=machine.get('model_policy') or {}
    if not (policy or machine.get('fixed_video_vae')) or kind in IDEO or kind in ('upscale','refmod_build','latent_decode') or TASKS[kind].get('adapter')=='maintenance':return options
    options=dict(options)
    if kind in ('image','image_edit','character_designer'):
        if not policy:return options
        if options.get('checkpoint')==policy.get('checkpoint',SULPHUR):
            for key in ('checkpoint','steps','cfg','sampler','shift','video_vae','video_vae_decode','lora'):
                options.pop(key,None)
            options['image_vae']='auto'
            options['quant']={k:v for k,v in options.get('quant',{}).items() if not k.startswith('vae-video-')}
        options.setdefault('checkpoint',MODEL_NAMES['image'][0])
        options.setdefault('image_vae','auto')
        options.setdefault('lora',['none'])
        return options
    if policy and kind not in ('viggle_swap','viggle_edit'):
        profile=TASKS[kind].get('profile')
        selected=task_profile(machine,profile).get('checkpoint') if profile in policy.get('profile_overrides',[]) else None
        options['checkpoint']=selected or policy.get('checkpoint',SULPHUR)
        options['lora']=[x for x in options.get('lora',[]) if not any(bad in x.lower() for bad in ('lightx2v','turbo_fusion','turbo_8step'))] or ([] if kind=='anyflow_video' else ['none'])
    options['video_vae']=VIDEO_INT8
    options['video_vae_decode']=options['video_vae']
    quant={k:v for k,v in options.get('quant',{}).items() if k not in ('vae-video-enc','vae-video-dec')}
    quant.update({'vae-video-enc':'int8','vae-video-dec':'int8'});options['quant']=quant
    return options

def validate_loras(value):
    if not isinstance(value,list) or any(not isinstance(x,str) or not x.strip() or x.startswith('-') for x in value):
        raise ValueError('LoRA options must be an array of file specifications')
    if 'none' in value and len(value)>1:raise ValueError('Remove lora none before adding weights')
    return value


def default_latent_chain(machine):
    # Leave older workers usable. An explicit True still goes through requirements().
    detail=((machine.get('health') or {}).get('checks',{}).get('tela') or {}).get('detail')
    installed=version(machine.get('engine_version') or machine.get('tela'))
    if installed==(0,0,0):
        installed=version(detail)
    return TASKS['native_long_video']['defaults']['latent_chain'] and (
        installed==(0,0,0) or installed>=(0,6,1))


def merged_options(kind,machine,explicit):
    if 'lora' in explicit:validate_loras(explicit['lora'])
    result=dict(TASKS[kind]['defaults'])
    if kind=='native_long_video':
        result['latent_chain']=default_latent_chain(machine)
    result.update(task_profile(machine,TASKS[kind].get('profile')))
    result.update(explicit)
    if kind=='inpaint' and 'mask_prompt' in explicit:
        result.setdefault('auto_mask','sam3')
    if kind in ('facefix','inpaint') and (explicit.get('auto_mask')=='manual' or explicit.get('mask_id') and 'auto_mask' not in explicit):
        result.pop('auto_mask',None)
    return apply_model_policy(kind,machine,result)


def expand_requests(request):
    """Expand independent pairs before prompts and seeds freeze; keep inputs intact."""
    if 'prompts' in request:
        shared=dict(request)
        prompts=shared.pop('prompts')
        for prompt in prompts:
            yield from expand_requests(dict(shared,prompt=prompt))
        return
    mode=TASKS[request['kind']].get('batch')
    if mode=='per_video':
        videos=list(dict.fromkeys(request.get('sources',[])))
        if not 1<=len(videos)<=10000:raise ValueError('Select 1 to 10,000 videos to dub')
        for video in videos:
            yield dict(request,sources=[video])
        return
    if mode=='per_image':
        images=list(dict.fromkeys(request.get('images',[])))
        if len(images)>10000:raise ValueError('At most 10,000 images')
        for image in images or [None]:
            yield dict(request,images=[image] if image else [])
        return
    if request['kind']=='ideogram':
        count=request.get('image_count',1)
        if type(count)!=int or not 1<=count<=100:raise ValueError('image_count must be 1..100')
        if request.get('secondary_images'):raise ValueError('Use ideogram_edit for reference images')
        import secrets
        seed=request.get('seed')
        if seed is None:seed=secrets.randbits(32)
        if type(seed)!=int or not 0<=seed<2**32:raise ValueError('Invalid seed')
        for i in range(count):yield dict(request,seed=(seed+i)%2**32)
        return
    if request['kind'] in ('image_edit','ideogram_edit','character_designer'):
        primary=request.get('images',[]);secondary=request.get('secondary_images',[])
        if not isinstance(primary,list) or len(primary)!=1:raise ValueError('Choose one primary image')
        if not isinstance(secondary,list) or len(secondary)>15:raise ValueError('At most 15 secondary images')
        if request['kind']=='character_designer' and len(secondary)>3:raise ValueError('At most three part references')
        images=primary+secondary
        if len(set(images))!=len(images):raise ValueError('Primary and secondary references must be distinct')
        count=request.get('image_count',1 if request['kind']=='character_designer' else 2)
        if type(count)!=int or not 1<=count<=100:raise ValueError('image_count must be 1..100')
        seed=request.get('seed')
        if seed is not None and (type(seed)!=int or not 0<=seed<2**32):raise ValueError('Invalid seed')
        import secrets
        start=secrets.randbits(32) if seed is None else seed
        for index in range(count):
            yield dict(request,images=images,seed=(start+index)%2**32)
        return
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
    if kind=='dub' and len(sources)!=1:raise ValueError('Each Dub job requires one video')
    if kind in ('image_edit','ideogram_edit','character_designer'):
        if not 1<=len(images)<=16 or any(a['category'] not in ('ref_char','ref_pics','ref_objects') for a in images) or sources or voices:
            raise ValueError('Multi-image editing requires 1..16 image references only')
        return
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
    latent.validate(kind,options,sources)
    if kind in IDEO:
        if any(options.get('quant',{}).get(part,'int8') not in ('int8','bf16') for part in ('dit','text')):
            raise ValueError('Ideogram supports INT8 or BF16 weights only')
        if options.get('snapback','off') not in ('on','off'):raise ValueError('Snapback must be on or off')
        if type(options.get('steps'))!=int or options['steps']<1:raise ValueError('Positive Ideogram steps required')
    if kind=='controlnet':
        strength,start,end=(float(options.get(k,v)) for k,v in [('control_strength',1),('control_start',0),('control_end',1)])
        if not (math.isfinite(strength) and strength>0 and 0<=start<end<=1):raise ValueError('Control strength must be positive and 0 <= start < end <= 1')
        if options.get('ref_cache','off')!='off' or options.get('ref_tokens')=='pcrg' or options.get('audio','none') not in ('none','generate'):raise ValueError('Incompatible ControlNet options')
    if kind=='dub' and options.get('audio')!='generate':raise ValueError('Dub generates audio')
    if kind=='extend':
        if options.get('audio') not in ('generate','none'):raise ValueError('Extend accepts generated audio or silence')
        if options.get('audio')=='none' and options.get('anchor_audio'):raise ValueError('Audio anchor requires audio output')
        anchor=options.get('anchor_frames',39)
        if type(anchor)!=int or not 0<anchor<frames:raise ValueError('Opening frame count must be shorter than the output')
        if any(type(options.get(k,False))!=bool for k in ('anchor_audio','soft_anchor')):raise ValueError('Invalid anchor switch')
        if not options.get('soft_anchor'):
            initial,stride=(39,51) if options.get('anchor_audio',False) else (5,17)
            if anchor<initial or (anchor-initial)%stride:raise ValueError(f'Use {initial}+{stride}k opening frames or soft conditioning')
        if options.get('anchor_audio') and not any(s.get('codec_type')=='audio' for s in sources[0]['info'].get('streams',[])):
            raise ValueError('The opening video has no audio')
    if options.get('spectral','off')!='off':
        if 'spectral' not in TASKS[kind]['form']['fields'] or options['spectral'] not in ('on','speed') or options.get('window_frames'):
            raise ValueError('Spectral Tracing requires a compatible single-stage H3 job')
        if any(s not in ('lcm','euler','piflow','res_multistep','dpmpp_2m') for s in options.get('samplers') or [options.get('sampler','euler')]):
            raise ValueError('Incompatible Spectral Tracing sampler')
    if kind=='image' and len(images)>1:raise ValueError('Each image job accepts at most one reference')
    if set(options)-SCALARS-SPECIAL:raise ValueError('Unknown native option(s): '+', '.join(sorted(set(options)-SCALARS-SPECIAL)))
    if set(options)-MODE_OPTIONS.get(kind,VIDEO):raise ValueError('Options do not apply to '+kind+': '+', '.join(sorted(set(options)-MODE_OPTIONS.get(kind,VIDEO))))
    if options.get('sampler','euler') not in SAMPLERS:raise ValueError('Unsupported sampler')
    if options.get('samplers') and any(x not in SAMPLERS for x in options['samplers']):raise ValueError('Unsupported sampler in comparison')
    for group in (images,sources,voices):
        if len(group)>(500 if kind=='latent_decode' else 256 if kind=='refmod_build' else 16):raise ValueError('Too many references for '+kind)
    if kind=='refmod_build' and len(images+sources+voices)>256:raise ValueError('At most 256 RefMod inputs')
    if frames<1 or frames>14400:raise ValueError('frames must be 1..14400')
    if kind=='image' and sources:raise ValueError('Still-image generation does not accept guide videos')
    if options.get('upscaler') and kind!='upscale':raise ValueError('Use a separate Upscale task to preserve output geometry')
    if kind=='upscale':
        spec=str(options.get('upscaler','relayvsr'))
        if spec.split(':')[0] in ('seedvr2','seedvr2-7b','relayvsr','relayvsr-x4'):
            scales=[part[1:] for part in spec.split(':')[1:] if part.startswith('x')]
            if len(scales)>1 or any(not re.fullmatch(r'\d+(?:\.\d+)?',s) or not 0<float(s)<=8 for s in scales):
                raise ValueError('Upscale requires one positive scale up to 8x')
            if scales and spec.startswith('relayvsr') and float(scales[0])!=(4 if spec.startswith('relayvsr-x4') else 2):
                raise ValueError('RelayVSR requires matching x2 or x4 weights. Use SeedVR2 for custom scales.')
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
    if kind=='facefix_pro':
        if 'tracking_id' in options and not re.fullmatch('[0-9a-f]{32}',str(options['tracking_id'])):raise ValueError('Invalid tracking job id')
        if len(sources)!=1 or len(images)>1 or options.get('audio') not in ('forced','none'):
            raise ValueError('FaceFix Pro requires one video and at most one reference per output')
        if options['face_target'] not in ('reference','center','largest') or options['face_vae'] not in ('fp16','machine'):
            raise ValueError('Invalid FaceFix Pro target or VAE')
        if options['face_target']=='reference' and not images:raise ValueError('請選擇主角參考圖，或改用中央／最大人臉。')
        if not isinstance(options['mask_prompt'],str) or not options['mask_prompt'].strip():raise ValueError('Specify a face mask prompt')
        for k,low,high in [('max_face_px',0,8192),('crop_mp',.25,2),('crop_scale',1.4,4),('blend_px',0,128),('steps',1,32),('sam3_threshold',.01,.99),('denoise',.01,1)]:
            if type(options[k]) not in (int,float) or not low<=options[k]<=high:raise ValueError('Invalid FaceFix Pro '+k)
        if any(type(options[k])!=int for k in ('steps','blend_px','max_face_px')) or any(type(options[k])!=bool for k in ('vosr2','preview_only','split_scenes')):
            raise ValueError('Invalid FaceFix Pro settings')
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
    v=version(known or machine.get('engine_version') or machine.get('tela'));minimum=TASKS[kind].get('minimum')
    if options.get('spectral','off')!='off' or str(options.get('upscaler','')).startswith('seedvr2-7b'):minimum='0.5.25'
    if any(options.get(key) is not None and options[key] is not False for key in LATENT_FIELDS.get(kind,())):
        minimum='0.6.1'
        installed=version(machine.get('engine_version') or machine.get('tela'))
        if installed!=(0,0,0):v=installed
    if minimum and v!=(0,0,0) and v<version(minimum):raise ValueError(f'{kind} requires Tela >= {minimum}; update this machine first')
    if (options.get('sampler')=='res_2s' or 'res_2s' in options.get('samplers',[])) and v!=(0,0,0) and v<(0,5,19):raise ValueError('res_2s requires Tela >= 0.5.19')

def model(name,machine):
    path=Path(name).expanduser()
    if path.is_file():return str(path.resolve())
    if __package__:from .model_store import locate
    else:from model_store import locate
    found=locate(machine,name,('diffusion_models','checkpoints','loras','vae','text_encoders','refmods','model_patches','detection'))
    if found:return str(found)
    raise ValueError('Missing model: '+name+'. Set an installed model path in task options or machine model_profiles.')

def resolve_profile(config):
    kind=config['kind'];options=dict(config['options']);m=config['machine']
    profile=TASKS[kind].get('profile')
    for key,value in task_profile(m,profile).items():options.setdefault(key,value)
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
    if kind=="facefix_pro":return options
    return apply_model_policy(kind,m,options)

def latent_arguments(options,machine,resolve_models,target_size=None):
    """Resolve catalog weights on the worker. Keep custom paths and modifiers intact."""
    if __package__:from .model_store import MODELS,installed_path
    else:from model_store import MODELS,installed_path
    spec=latent.target_spec(options['latent_upscaler'],target_size)
    name,_,suffix=spec.partition(':')
    entry=next((m for m in MODELS.values() if m.get('category')=='latent_upscale_models'
                and name in (m['name'],*m.get('aliases',[]))),None)
    def weight(model):
        if not resolve_models:return model['name']
        path=installed_path(machine,model)
        if not path:raise ValueError('Missing '+model['name']+'. Run Check and install models on this machine.')
        return str(path)
    if entry:
        spec=weight(entry)+(':'+suffix if suffix else '')
        for key in entry.get('requires',[]):
            adapter=MODELS[key]
            loras=[v for v in options.get('lora',[]) if v!='none']
            if not any(adapter['name'] in v for v in loras):
                loras.append(weight(adapter)+':1.0')
            options['lora']=loras
    if 'spark_warmup' in options:spec+=':spark-warmup='+str(options['spark_warmup'])
    return ['--latent-upscaler',spec]


def command(config,base,folder,resolve_models=True):
    kind=config['kind'];m=config['machine'];o=resolve_profile(config) if resolve_models else dict(config['options'])
    def asset(key):
        if key==config.get('pose_map_id'):return str(folder/'pose-map.png')
        return str(base/'blobs'/config['asset_map'][key]['blob'])
    ext=config['output_ext'];output=folder/('native.pending.'+ext)
    if kind=='latent_decode':
        paths=[asset(x['id']) for x in config['refs']]
        return latent.decode_command(config,paths,latent.overlaps(o,len(paths)),output),output
    if kind=='refmod_build':
        from_model=m.get('env',{}).get('TELA_MODELS','').split(os.pathsep)[0]
        args=[m['tela'],'refmod']
        if from_model and not m.get('comfy_root'):args+=['--models',from_model]
        if m.get('model_policy') or m.get('fixed_video_vae'):
            vae=VIDEO_INT8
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
    if TASKS[kind].get('profile') and kind not in IDEO:
        # Reuse encoders/codecs, while discarding model-specific sampler/LoRA settings.
        preset=Path(m['preset'])
        if preset.is_file():
            for line in preset.read_text(encoding='utf-8-sig').splitlines():
                if '=' in line and not line.lstrip().startswith('#'):
                    k,v=line.split('=',1)
                    if kind in ('image','image_edit','character_designer') and k.strip()!='text-encoder':continue
                    if k.strip() in ('text-encoder','video-vae','video-vae-decode','audio-vae') and k.strip().replace('-','_') not in o:args += ['--'+k.strip(),v.strip()]
    if kind!='dub' and o.get('snapback')!='on':args+=['--size',config['size']]
    if kind not in IDEO and kind!='dub':args+=['--frames',str(config['frames'])]
    args+=['--seed',str(config['seed']),'-o',str(output)]
    if kind in ('controlnet','extend','dub'):
        source=asset(config['source']['id'])
        if kind=='controlnet':
            patch='minimax_h3_fun_controlnet_union_2.0_pruned_int8_convrot.safetensors'
            if resolve_models:patch=model(patch,m)
            spec=':'.join(str(float(o.get(k,v))) for k,v in [('control_strength',1),('control_start',0),('control_end',1)])
            args+=['--controlnet',patch+':'+spec,'--control',source,'--window-frames','0']
        elif kind=='extend':
            suffix=(':'+o['anchor_side'] if o.get('anchor_side') else '')+('' if o.get('anchor_audio') else ':no-audio')+(':soft' if o.get('soft_anchor') else '')
            args+=['--extend',source+':'+str(o.get('anchor_frames',39))+suffix]
        else:args+=['--dub',source]
    if o.get('spectral','off')!='off' and 'window_frames' not in o:args+=['--window-frames','0']
    if o.get('prefix_noise_aug'):args+=['--prefix-noise-aug',str(o['prefix_noise_aug'])]
    if o.get('latent_upscaler'):
        args+=latent_arguments(o,m,resolve_models,config.get('latent_target_size'))
    if not o.get('shots'):args += ['--prompt','@'+str(folder/'prompt.txt')]
    skip=set()
    if kind=='keyframe_video':skip={o.get('first_frame_id'),o.get('last_frame_id')}
    if str(o.get('audio','')).startswith('asset:'):skip.add(o['audio'][6:])
    for index,item in enumerate(config['refs']):
        if item['id'] not in skip:args += ['--ref',asset(item['id'])+((':'+item['size']) if item.get('size') else '')]
        if index==0 and config.get('sheet_guide'):args+=['--ref',str(folder/'layout.png')+':0.92mp']
    for key,flag in (('first_frame_id','first-frame'),('last_frame_id','last-frame'),('canvas_id','canvas'),('mask_id','mask')):
        value=config.get('_prepared_media',{}).get(key)
        if o.get(key) or value:
            value=value or asset(o[key])
            if key=='mask_id':value+=':feather='+str(int(o.get('mask_feather',12)))
            args += ['--'+flag,value]
    for key in sorted(SCALARS-{'preset','mask_feather'}):
        if key in o:
            value=o[key]
            if key in ('checkpoint','text_encoder','vae','video_vae','video_vae_decode','audio_vae','dwd_adapter') and resolve_models:value=model(str(value),m)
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
    # Older frozen latent jobs emitted their final size directly without a crop.
    canvas=config.get('size')
    if config['options'].get('latent_upscaler'):
        canvas=config.get('latent_target_size',config.get('final_size'))
    if config.get('final_size')!=canvas and ext in ('png','mp4') and config['kind'] not in ('upscale','dub') and config['options'].get('snapback')!='on':
        w,h=map(int,config['final_size'].split('x'));native=tuple(map(int,canvas.split('x')))
        x=(native[0]-w)//2;y=(native[1]-h)//2
        args=['ffmpeg','-nostdin','-v','error','-y','-threads','1','-i',str(pending),'-filter_threads','1','-vf',f'crop={w}:{h}:{x}:{y}']
        if ext=='mp4':args+=['-c:v','libx264','-threads','1','-preset','veryfast','-crf','18','-c:a','copy','-movflags','+faststart']
        args += [str(output)];subprocess.run(args,capture_output=True,check=True)
    else:os.replace(pending,output)
    verify(output,ext)
    return output


def tracked_process(args,folder,cwd=None):
    from long_render import atomic_json
    try:from .agent import process_stamp
    except ImportError:from agent import process_stamp
    with subprocess.Popen(args,stdout=sys.stdout,stderr=sys.stderr,cwd=cwd) as child:
        atomic_json(folder/'native-child.json',{'pid':child.pid,'pid_stamp':process_stamp(child.pid)})
        code=child.wait()
        if code:raise subprocess.CalledProcessError(code,args)


def prepare_canvas(config,base,folder):
    if config['kind'] not in ('inpaint','facefix','facefix_pro'):return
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
        if key=='mask_id' and (config['kind']=='facefix_pro' or o.get('auto_mask')=='sam3'):continue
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


def face_schedule(denoise,steps):
    # Invert the symmetric Beta(.6,.6) CDF on its lower half by integrating
    # the binomial series. Mirror the other half, then apply H3 video shift 12.
    def cdf(x):
        term=1.0
        acc=1/.6
        for n in range(1,50):
            term*=x*(n-.6)/n
            acc+=term/(n+.6)
        return x**.6*acc*math.gamma(1.2)/math.gamma(.6)**2
    total=int(steps/denoise)
    values=[]
    for i in range(steps,0,-1):
        q=i/total
        lo,hi=0.,.5
        for _ in range(32):
            mid=(lo+hi)/2
            if cdf(mid)<min(q,1-q):lo=mid
            else:hi=mid
        x=.5 if q==.5 else mid if q<.5 else 1-mid
        t=(round(x*999)+1)/1000
        sigma=12*t/(1+11*t)
        if values and sigma>=values[-1]:sigma=values[-1]*.999
        values.append(sigma)
    return ','.join(format(s,'.9g') for s in values+[0])


def reuse_tracking(config,base,folder):
    key=config['options'].get('tracking_id')
    if not key:return False
    if not re.fullmatch('[0-9a-f]{32}',key):raise ValueError('Invalid tracking job')
    src=base/'jobs'/key
    if src==folder or not (src/'native-state.json').is_file():return False
    old=json.loads((src/'config.json').read_text(encoding='utf8'))
    if old['kind']!='facefix_pro':return False
    def signature(c):
        return (c['source']['blob'],[x['blob'] for x in c['images']],c['size'],c['final_size'],c['frames'],
                [c['options'].get(k) for k in ('mask_prompt','sam3_threshold','crop_mp','crop_scale','face_target','split_scenes')])
    if signature(old)!=signature(config):return False
    plan=src/'tracks.json'
    if not plan.is_file():return False
    files=[plan,src/'canvas.prepared.mp4']+[src/str(i)/name for i,_ in enumerate(json.loads(plan.read_text())['parts']) for name in ('crop.mp4','mask.mp4')]
    if not all(path.is_file() for path in files):return False
    for path in files:
        target=folder/path.relative_to(src)
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(path,target)
    print('Reusing verified tracking inputs from',key,flush=True)
    return True


def protect_closeups(plan,limit):
    # Only adjust compositing. Preserve reusable raw tracking data.
    for part in plan['parts']:
        weights=[max(0.,min(1.,4*(1-row[3]*row[-1]/limit))) if limit else 1. for row in part['coords']]
        part['weights']=weights
        if not any(weights):part['active']=False
    if not any(p['active'] for p in plan['parts']):
        raise ValueError('No faces below the height limit. Increase max_face_px or set it to 0.')


def run_face_pro(config,base,folder):
    o=config['options'];m=config['machine']
    if not m.get('vlm_python') or not m.get('comfy_root'):
        raise ValueError('FaceFix Pro requires the ComfyUI root and external Python in machine settings.')
    helper=[m['vlm_python'],str(Path(__file__).with_name('face_pro.py')),str(folder),str(base)]
    from long_render import atomic_json
    def progress(done,total):
        atomic_json(folder/'face-progress.json',dict(done=done,total=total))
    progress(0,2)
    if not reuse_tracking(config,base,folder):
        prepare_canvas(config,base,folder)
        sam=model('sam3.1_multiplex_fp16.safetensors',m)
        tracked_process(helper+['track',sam],folder)
    plan=json.loads((folder/'tracks.json').read_text(encoding='utf8'))
    protect_closeups(plan,o.get('max_face_px',0))
    (folder/'composite.json').write_text(json.dumps(plan),encoding='utf8')
    total=2 if o['preview_only'] else 2+sum(p['active'] for p in plan['parts'])+int(o['vosr2'])
    done=1
    progress(done,total)
    if not o['preview_only']:
        opts=dict(o,audio='none',diff_diffusion='on',sampler='euler',mask_feather=12,
                  knots=face_schedule(o['denoise'],o['steps']))
        opts['denoise']=float(opts['knots'].split(',')[0])
        del opts['steps']
        if o['face_vae']=='fp16':
            opts['video_vae']=opts['video_vae_decode']='minimax_h3_video_vae_fp16.safetensors'
            opts['quant']={**opts.get('quant',{}),'vae-video-enc':'fp16','vae-video-dec':'fp16'}
        side=plan['side']
        for index,part in enumerate(plan['parts']):
            if (folder/'cancel').exists():raise InterruptedError()
            path=folder/str(index)
            if not part['active']:continue
            task=dict(config,options=opts,size=f'{side}x{side}',frames=part['frames'],
                      _prepared_media={'canvas_id':str(path/'crop.mp4'),'mask_id':str(path/'mask.mp4')})
            cmd,_=command(task,base,folder)
            cmd[cmd.index('-o')+1]=str(path/'result.mp4')
            cmd+=['--crf','12']
            print('FaceFix Pro',index+1,'of',len(plan['parts']),json.dumps(cmd,ensure_ascii=False),flush=True)
            tracked_process(cmd,folder)
            done+=1
            progress(done,total)
        if o['vosr2']:
            tracked_process(helper+['enhance'],folder)
            progress(done+1,total)
    tracked_process(helper+['merge'],folder)
    progress(total,total)
    return folder/'native.pending.mp4'


def seed_windows(count,width,height,scale):
    # Tela's internal DiT batch does not limit whole-clip FP32 VAE output.
    # Bound the decoded tensor to ~1.5 GiB. Keep context at internal cuts.
    limit=max(5,min(97,int(128_000_000/(width*height*scale**2))))
    if count<=limit:
        return []
    pad=min(4,limit//4)
    stride=max(1,(limit-2*pad)//4)*4
    stride=min(stride,limit-2*pad)
    return [(max(0,i-pad),min(count,i+stride+pad),i,max(0,min(count-i,stride)))
            for i in range(0,count,stride)]


def video_info(path):
    raw=subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-count_frames',
        '-show_entries','stream=width,height,nb_read_frames,avg_frame_rate','-of','json',str(path)])
    stream=json.loads(raw)['streams'][0]
    return int(stream['nb_read_frames']),stream['width'],stream['height'],Fraction(stream['avg_frame_rate'])


def render_upscale_parts(cmd,folder,pending):
    import tempfile
    spec=cmd[cmd.index('--upscaler')+1]
    if spec.split(':')[0] not in ('seedvr2','seedvr2-7b'):return False
    source=cmd[cmd.index('-i')+1]
    count,w,h,rate=video_info(source)
    scale=next((float(p[1:]) for p in spec.split(':')[1:] if p.startswith('x')),2.)
    windows=seed_windows(count,w,h,scale)
    if not windows:return False
    ff=['ffmpeg','-nostdin','-v','error','-y','-threads','4']
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        root=Path(tmp)
        clip=str(root/'clip.mp4')
        raw=str(root/'scaled.mp4')
        parts=[]
        for index,(start,end,first,length) in enumerate(windows):
            print(f'SeedVR2 {index+1}/{len(windows)} frames {first+1}-{first+length} of {count}',flush=True)
            def trim(a,b):
                return f'trim=start_frame={a}:end_frame={b},setpts=N*{rate.denominator}/({rate.numerator}*TB)'
            tracked_process(ff+['-i',source,'-an','-vf',trim(start,end),'-r',str(rate),
                '-c:v','libx264','-preset','ultrafast','-crf','0',clip],folder)
            part=cmd.copy()
            part[part.index('-i')+1]=clip
            part[part.index('-o')+1]=raw
            tracked_process(part,folder)
            name=f'part{index}.mp4'
            tracked_process(ff+['-i',raw,'-an','-vf',trim(first-start,first-start+length),
                '-r',str(rate),'-c:v','libx264','-preset','veryfast','-crf','15','-pix_fmt','yuv420p',
                '-bf','0',str(root/name)],folder)
            Path(raw).unlink()
            parts.append('file '+name)
        manifest=root/'list.txt'
        manifest.write_text('\n'.join(parts)+'\n',encoding='ascii')
        tracked_process(ff+['-f','concat','-safe','1','-i',str(manifest),'-i',source,
            '-map','0:v:0','-map','1:a:0?','-c:v','copy','-c:a','aac','-b:a','192k',
            '-movflags','+faststart',str(pending)],folder)
        if video_info(pending)[0]!=count:raise ValueError('SeedVR2 output frame count mismatch')
    return True


def main():
    import argparse
    from long_render import atomic_json
    parser=argparse.ArgumentParser();parser.add_argument('config',type=Path);parser.add_argument('base',type=Path);parser.add_argument('folder',type=Path)
    args=parser.parse_args();config=json.loads(args.config.read_text(encoding='utf-8'))
    if config.get('comfy'):
        from comfy_job import run
        pending=run(config,args.base,args.folder)
        config['final_size']=config['size']  # Workflow already scaled the video.
    elif config['kind']=='latent_decode' or config['options'].get('latent_chain') or config['options'].get('keep_latent'):
        pending=latent.run(config,args.base,args.folder,command,tracked_process)
    elif config['kind']=='facefix_pro':
        pending=run_face_pro(config,args.base,args.folder)
        config['size']=config['final_size']  # Merged directly at the requested size.
    else:
        if config.get('pose_map_id'):
            machine=config['machine']
            frame=args.base/'blobs'/config['asset_map'][config['pose_map_id']]['blob']
            model_path=Path(model('vitpose-l-wholebody.onnx',machine))
            if not model_path.is_file():raise ValueError('Missing pose detector: '+str(model_path))
            tracked_process([machine['vlm_python'],str(Path(__file__).with_name('pose_map.py')),
                             str(frame),str(model_path),str(args.folder/'pose-map.png')],args.folder)
        prepare_canvas(config,args.base,args.folder)
        if config.get('sheet_guide'):
            from sheet_guide import png
            (args.folder/'layout.png').write_bytes(png(config['sheet_guide']))
        command_line,pending=command(config,args.base,args.folder)
        if pending.exists():os.replace(pending,pending.with_name('uncommitted.'+str(os.getpid())+'.'+pending.name))
        print(json.dumps(command_line,ensure_ascii=False),flush=True)
        if not (config['kind']=='upscale' and pending.suffix=='.mp4' and render_upscale_parts(command_line,args.folder,pending)):
            tracked_process(command_line,args.folder)
    output=finish(config,args.folder,pending)
    with output.open('rb') as stream:checksum=hashlib.file_digest(stream,'sha256').hexdigest()
    receipt={'sha256':checksum,'bytes':output.stat().st_size}
    if config['options'].get('keep_latent'):
        receipt['latent_sha256']=latent.digest(args.folder/'output.safetensors')
    atomic_json(args.folder/'native-state.json',receipt)


if __name__=='__main__':main()
