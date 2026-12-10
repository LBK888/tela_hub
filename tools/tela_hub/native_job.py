"""Typed native recipes shared by planning, preview and detached execution."""
from __future__ import annotations
import json,math,os,re,shutil,struct,sys,hashlib
from pathlib import Path
from fractions import Fraction
import quiet_process as subprocess
try:
    from .catalog import TASKS,SAMPLERS
except ImportError:
    from catalog import TASKS,SAMPLERS

MODEL_NAMES={
 'image':('minimax_h3_image_pruned_int8_convrot.safetensors',),
 'fl2va':('minimax_h3_fl2va_pruned_int8_convrot.safetensors','minimax-h3-fl2va-int4.safetensors'),
 'viggle_swap':('viggle_remake_swap_pruned_int8_convrot.safetensors','viggle-remake-swap-int4.safetensors'),
 'viggle_edit':('viggle_remake_edit_pruned_int8_convrot.safetensors','viggle-remake-edit-int4.safetensors'),
}
SCALARS={'checkpoint','preset','text_encoder','image_vae','dwd_adapter','sampler','steps','cfg','shift','audio',
 'window_frames','window_overlap','window_blend','window_rope','ref_cache','pins','knots','keyframe_until',
 'denoise','diff_diffusion','mask_feather','vram_budget','cuda_graph','ref_tokens','upscaler'}
SPECIAL={'first_frame_id','last_frame_id','canvas_id','mask_id','refmods','shots','lora','quant',
 'concept','retention','dtype','max_seconds','output_format','samplers'}

def version(text):
    m=re.search(r'(\d+)\.(\d+)\.(\d+)',str(text));return tuple(map(int,m.groups())) if m else (0,0,0)

def validate(kind,options,images,sources,voices,extras,frames):
    if set(options)-SCALARS-SPECIAL:raise ValueError('Unknown native option(s): '+', '.join(sorted(set(options)-SCALARS-SPECIAL)))
    if options.get('sampler','euler') not in SAMPLERS:raise ValueError('Unsupported sampler')
    if options.get('samplers') and any(x not in SAMPLERS for x in options['samplers']):raise ValueError('Unsupported sampler in comparison')
    for group in (images,sources,voices):
        if len(group)>16:raise ValueError('At most 16 references of each media type')
    if frames<1 or frames>14400:raise ValueError('frames must be 1..14400')
    if kind=='image' and sources:raise ValueError('Still-image generation does not accept guide videos')
    if kind in ('multi_reference','reference_cache') and not images+sources+voices:raise ValueError('Select at least one reference')
    if len(voices)>1 and options.get('audio')=='forced':raise ValueError('Multiple voice references require generated audio')
    if kind in ('viggle_swap','viggle_edit') and len(sources)!=1:raise ValueError('Viggle requires one guide video')
    if kind=='keyframe_video' and not(options.get('first_frame_id') or options.get('last_frame_id')):raise ValueError('Select a first and/or last frame')
    if kind in ('inpaint','facefix') and not(options.get('canvas_id') and options.get('mask_id')):raise ValueError('Canvas and mask are required')
    if kind=='facefix' and (options.get('pins') or options.get('first_frame_id') or options.get('last_frame_id')):raise ValueError('FaceFix cannot be combined with frame pins')
    if kind=='refmod_build' and not images+sources+voices:raise ValueError('RefMod build needs reference media')
    if kind=='refmod_render' and not options.get('refmods'):raise ValueError('Select at least one RefMod')
    if kind=='storyboard' and not options.get('shots'):raise ValueError('Provide an ordered shots array')
    if kind=='upscale' and len(images)+len(sources)!=1:raise ValueError('Select one image or one video to upscale')
    if not 0<=float(options.get('denoise',1))<=1:raise ValueError('denoise must be 0..1')
    if options.get('dwd_adapter') and float(options.get('cfg',1))>1:raise ValueError('DWD requires cfg=1')
    if options.get('dwd_adapter') and options.get('window_frames'):raise ValueError('DWD cannot use native windowing')
    if options.get('shots'):
        shots=options['shots'].get('shots') if isinstance(options['shots'],dict) else options['shots']
        if not isinstance(shots,list) or not shots:raise ValueError('shots must be a nonempty list')
        for shot in shots:
            if 'frames' in shot and 'seconds' in shot:raise ValueError('Each shot accepts frames or seconds, not both')
            if not isinstance(shot.get('prompt'),str) or not shot['prompt'].strip():raise ValueError('Each shot requires its own prompt')
    if kind=='native_long_video' and options.get('ref_cache','off')!='off':raise ValueError('Native windowing cannot use reference cache')
    if options.get('window_frames'):
        w=int(options['window_frames']);o=int(options.get('window_overlap',0))
        if not 5<=w<=frames or not 0<=o<w:raise ValueError('Invalid window size/overlap')
        blend=str(options.get('window_blend','average')).split(':')[0]
        if options.get('sampler','euler') in ('res_multistep','er_sde','dpmpp_2m','dpmpp_2m_sde','dpmpp_3m_sde') and blend!='pin':raise ValueError('History samplers require pin window blending')

def requirements(kind,options,machine):
    known=machine.get('health',{}).get('checks',{}).get('tela',{}).get('detail','') if machine.get('health') else ''
    v=version(known);minimum=TASKS[kind].get('minimum')
    if minimum and v!=(0,0,0) and v<version(minimum):raise ValueError(f'{kind} requires Tela >= {minimum}; update this machine first')
    if options.get('sampler')=='res_2s' and v!=(0,0,0) and v<(0,5,19):raise ValueError('res_2s requires Tela >= 0.5.19')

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
    if profile=='anyflow':options.setdefault('preset','anyflow2-ref2va')
    if profile=='pi' and not options.get('dwd_adapter'):raise ValueError('pi-H3 requires a matching FL2VA checkpoint and dwd_adapter')
    # Never stack a new distiller on a user preset with already fused turbo weights.
    if profile in ('image','fl2va','pi'):
        options.setdefault('lora',['none'])
    return options

def command(config,base,folder,resolve_models=True):
    kind=config['kind'];m=config['machine'];o=resolve_profile(config) if resolve_models else dict(config['options'])
    def asset(key):return str(base/'blobs'/config['asset_map'][key]['blob'])
    ext=config['output_ext'];output=folder/('native.pending.'+ext)
    if kind=='refmod_build':
        args=[m['tela'],'refmod']
        for item in config['refs']:args += ['--ref',asset(item['id'])+((':'+item['size']) if item.get('size') else '')]
        args += ['--concept',str(o.get('concept','character')),'--dtype',str(o.get('dtype','f16')),'-o',str(output)]
        for k in ('retention','max_seconds'):
            if k in o:args += ['--'+k.replace('_','-'),str(o[k])]
        return args,output
    args=[m['tela'],'render']
    if kind=='upscale':
        args += ['-i',asset(config['refs'][0]['id']),'--upscaler',str(o.get('upscaler','relayvsr')),'-o',str(output)]
        return args,output
    if 'preset' in o:args += ['--preset',str(o['preset'])]
    elif not TASKS[kind].get('profile'):args += ['--preset',m['preset']]
    else:
        # Reuse encoders/codecs, while discarding model-specific sampler/LoRA settings.
        preset=Path(m['preset'])
        if preset.is_file():
            for line in preset.read_text(encoding='utf-8-sig').splitlines():
                if '=' in line and not line.lstrip().startswith('#'):
                    k,v=line.split('=',1)
                    if k.strip() in ('text-encoder','video-vae','video-vae-decode','audio-vae'):args += ['--'+k.strip(),v.strip()]
    args += ['--size',config['size'],'--frames',str(config['frames']),'--seed',str(config['seed']),'-o',str(output)]
    if not o.get('shots'):args += ['--prompt','@'+str(folder/'prompt.txt')]
    skip=set()
    if kind=='keyframe_video':skip={o.get('first_frame_id'),o.get('last_frame_id')}
    for item in config['refs']:
        if item['id'] not in skip:args += ['--ref',asset(item['id'])+((':'+item['size']) if item.get('size') else '')]
    for key,flag in (('first_frame_id','first-frame'),('last_frame_id','last-frame'),('canvas_id','canvas'),('mask_id','mask')):
        if o.get(key):
            value=asset(o[key])
            if key=='mask_id':value+=':feather='+str(int(o.get('mask_feather',12)))
            args += ['--'+flag,value]
    for key in sorted(SCALARS-{'preset','mask_feather'}):
        if key in o:
            value=o[key]
            if key in ('checkpoint','text_encoder','dwd_adapter') and resolve_models:value=model(str(value),m)
            if key=='audio' and str(value).startswith('asset:'):value=asset(str(value)[6:])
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
