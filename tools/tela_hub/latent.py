"""H3 AV latents. Shared by draft validation and the frozen native worker."""
import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path

if __package__:
    from .continuity import parts, window_lengths
else:
    from continuity import parts, window_lengths


def inspect_latent(path):
    """Read only tensor descriptors. Never interpret checkpoint weights as AV data."""
    path = Path(path)
    with path.open('rb') as stream:
        size = int.from_bytes(stream.read(8), 'little')
        if not 2 <= size <= min(16 << 20, path.stat().st_size - 8):
            raise ValueError('Invalid H3 latent header length')
        header = json.loads(stream.read(size))
    if not isinstance(header, dict) or 'video' not in header or 'audio_state' in header:
        raise ValueError('Supply a completed H3 AV latent, not a checkpoint or an early stop')
    if set(header) - {'__metadata__','video','audio'}:
        raise ValueError('Unexpected tensors in H3 latent')
    intervals = []
    for name in ('video','audio'):
        if name not in header:
            continue
        desc = header[name]
        shape = desc.get('shape') if isinstance(desc,dict) else None
        if not isinstance(shape,list) or not all(type(x) is int and 0 < x <= 2**31-1 for x in shape):
            raise ValueError('Invalid latent tensor shape')
        width = {'F32':4,'F16':2,'BF16':2}.get(desc.get('dtype'))
        offsets = desc.get('data_offsets')
        if not width or not isinstance(offsets,list) or len(offsets)!=2 or not all(type(x) is int for x in offsets):
            raise ValueError('Invalid latent tensor descriptor')
        if offsets[1]-offsets[0] != width*math.prod(shape):
            raise ValueError('Latent tensor byte count mismatch')
        intervals.append(offsets)
        if name == 'audio' and (len(shape)!=3 or shape[:2]!=[32,2]):
            raise ValueError('Invalid H3 stereo tensor')
    end = 0
    for start,stop in sorted(intervals):
        if start!=end:
            raise ValueError('Invalid latent tensor offsets')
        end = stop
    if 8+size+end != path.stat().st_size:
        raise ValueError('Incomplete latent data')
    shape = header['video']['shape']
    if len(shape)!=4 or shape[0]!=24 or (shape[1]!=1 and (shape[1]-2)%5):
        raise ValueError('Expected H3 video [24, T, H, W] with T=1 or 2+5k')
    _,ticks,h,w = shape
    frames = 1 if ticks==1 else 5+17*((ticks-2)//5)
    streams = [dict(codec_type='video',width=w*16,height=h*16,sample_aspect_ratio='1:1')]
    if 'audio' in header:
        streams.append(dict(codec_type='audio'))
    return dict(streams=streams,format=dict(duration=frames/24),frames=frames,
                size=f'{w*16}x{h*16}',audio='audio' in header)


def overlaps(options,n):
    values = options.get('decode_overlaps',[options.get('decode_overlap','auto')]*(n-1))
    if not isinstance(values,list) or len(values)!=n-1:
        raise ValueError('Provide one decode_overlaps entry per join')
    for v in [options.get('decode_overlap','auto'),*values]:
        if v!='auto' and (type(v)!=int or v<5 or (v-5)%17):
            raise ValueError('Overlap must be auto or 5 + 17k frames')
    return values


def decode_plan(sources,o):
    infos = [s['info'] for s in sources]
    first = infos[0]
    if any((x['size'],x['audio'])!=(first['size'],first['audio']) for x in infos):
        raise ValueError('All segments must have identical dimensions and audio presence')
    fmt = o['decode_format']
    if fmt not in ('mp4','png','safetensors') or (fmt=='png' and first['frames']!=1):
        raise ValueError('Choose MP4, merged Latent, or PNG for a single still')
    if first['frames']==1 and fmt=='mp4':
        raise ValueError('Use PNG for a still latent')
    joins = overlaps(o,len(infos))
    for prev,cur,v in zip(infos,infos[1:],joins):
        if min(prev['frames'],cur['frames'])<5 or v!='auto' and (v>prev['frames'] or v>=cur['frames']):
            raise ValueError('Overlap exceeds source or leaves no new frames')
    return None if 'auto' in joins else sum(x['frames'] for x in infos)-sum(joins)


_TARGET = re.compile(r':(size=[^:]+|x[\d.]+)(?=:|$)')


def plan_upscale(config, cap):
    """Start from the normal MP-limited canvas and crop. Only stage one is smaller."""
    spec=config['options']['latent_upscaler']
    if spec.lower().startswith('none:'):
        if ':denoise=' not in spec or re.search(r':(?:size=|x\d)',spec):
            raise ValueError('Use none:denoise=<d> without a target size')
        config['latent_target_size']=config['size']
        return
    targets=_TARGET.findall(spec)
    if len(targets)>1:raise ValueError('Choose one upscaling size or factor')
    target=targets[0] if targets else 'x2'
    canvas=config['size']
    scale=2
    if target.startswith('size='):
        dims=target[5:].lower().split('x')
        if len(dims)!=2 or any(not d.isdecimal() or int(d)<=0 or int(d)%32 for d in dims):
            raise ValueError('Latent upscaler size must use multiples of 32')
        if int(dims[0])*int(dims[1])>cap:
            raise ValueError('Latent upscaler size exceeds the output MP limit. Increase MP or use :x2.')
        canvas=config['final_size']='x'.join(dims)
    else:
        scale=float(target[1:])
        if not math.isfinite(scale) or scale<1:raise ValueError('Latent upscale factor must be at least 1')
    config['latent_target_size']=canvas
    # Both stages require multiples of 32. Round half up, then pass the exact
    # stage-two canvas to Tela so first-stage rounding never increases the cap.
    config['size']='x'.join(str(32*max(1,math.floor(int(d)/scale/32+0.5))) for d in canvas.split('x'))


def target_spec(spec, canvas):
    """Preserve the editable factor in options and resolve it only for execution."""
    if not canvas or spec.lower().startswith('none:'):return spec
    return _TARGET.sub('',spec)+':size='+canvas


def validate(kind,o,sources):
    for flag in ('latent_chain','keep_latent'):
        if flag in o and type(o[flag])!=bool:
            raise ValueError(flag+' must be a boolean')
    for key,limit in [('prefix_noise_aug',.5),('spark_warmup',1)]:
        if key in o and (type(o[key]) not in (int,float) or not 0<=o[key]<=limit):
            raise ValueError(f'{key} must be between 0 and {limit}')
    if o.get('anchor_side','head') not in ('head','tail'):
        raise ValueError('anchor_side must be head or tail')
    if kind=='extend' and sources[0]['category']=='ref_latents':
        if o.get('soft_anchor') or type(o.get('anchor_frames',39))!=int or (o.get('anchor_frames',39)-5)%17:
            raise ValueError('H3 latents require a locked 5 + 17k frame anchor')
    if 'latent_lengths' in o and not o.get('latent_chain'):
        raise ValueError('Per-segment lengths require latent chaining')
    if o.get('latent_chain'):
        if o.get('audio','generate') not in ('generate','none'):
            raise ValueError('Latent chains support generated audio or silence')
        if o.get('window_rope','local')!='local' or o.get('window_blend','auto') not in ('auto','pin'):
            raise ValueError('Latent chains use locked tail anchors and local positions')
    if o.get('prefix_noise_aug'):
        if o.get('soft_anchor'):
            raise ValueError('Prefix noise requires a locked anchor')
        if kind=='native_long_video' and not o.get('latent_chain') and str(o.get('window_blend')).split(':')[0] not in ('pin','warmup'):
            raise ValueError('Prefix noise requires pin or warmup blending')
    if 'spark_warmup' in o and not o.get('latent_upscaler'):
        raise ValueError('Select a latent upscaler before setting Spark warmup')
    if 'latent_upscaler' in o:
        if o.get('spectral','off')!='off':raise ValueError('Disable Spectral Tracing for latent upscaling')
        spec = o['latent_upscaler']
        if not isinstance(spec,str) or not spec.strip() or spec.startswith('-') or spec=='none':
            raise ValueError('Provide a native latent upscaler model or specification')
        if 'spark_warmup' in o and ':spark-warmup=' in spec:
            raise ValueError('Specify Spark warmup once')
        split=re.search(r':(\d+)\+(\d+)(?=:|$)',spec)
        if split:
            total=sum(map(int,split.groups()))
            if ':denoise=' in spec or ':steps=' in spec or int(o.get('steps',total))!=total:
                raise ValueError('Split passes must match total steps and cannot use :denoise or :steps')
            o.setdefault('steps',total)
        if 'spark_warmup' in o or ':spark-warmup=' in spec:
            if not split and ':denoise=' not in spec and not spec.startswith('taomate_refvsr_upsampler.safetensors:'):
                raise ValueError('Spark warmup requires a second pass. Add :6+2 or :denoise=0.3')
        if o.get('keep_latent') or o.get('window_frames'):
            raise ValueError('Use two-stage upscaling on a single render without latent export')


def decode_command(config,paths,joins,target):
    o = config['options']
    cmd = [config['machine']['tela'],'decode',str(paths[0])]
    cmd.extend(f'{path}:overlap={value}' for path,value in zip(paths[1:],joins))
    cmd += ['-o',str(target)]
    if target.suffix!='.safetensors':
        if o.get('vram_budget'):
            cmd += ['--vram-budget',str(o['vram_budget'])]
        quant = o.get('quant',{}).get('vae-video-dec')
        if quant:
            cmd += ['--quant','vae-video-dec='+quant]
    return cmd


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def run(config,base,folder,command,tracked):
    """Run under one agent lease. Each completed segment has a durable receipt."""
    from long_render import atomic_json
    o = config['options']
    out = folder/('native.pending.'+config['output_ext'])
    work = folder/'latent-work'
    work.mkdir(exist_ok=True)
    def launch(cmd,target,cwd=None):
        if (folder/'cancel').exists():
            raise InterruptedError('Cancelled before next latent stage')
        if target.exists():
            os.replace(target,work/(str(os.getpid())+'.uncommitted.'+target.name))
        print(json.dumps(cmd,ensure_ascii=False),flush=True)
        if cwd is None:tracked(cmd,folder)
        else:tracked(cmd,folder,cwd=cwd)

    def decode(inputs,joins,target):
        cmd=decode_command(config,inputs,joins,target)
        if os.name!='nt' or sum(len(arg.encode('utf-16-le'))//2+3 for arg in cmd)<32000:
            launch(cmd,target)
            return
        # Windows limits the entire command line. Use short, job-local hard
        # links on the worker volume; the source blobs remain immutable.
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            short=[]
            for index,path in enumerate(inputs):
                alias=Path(tmp)/f'{index}.safetensors'
                os.link(path,alias)
                short.append(alias.name)
            launch(decode_command(config,short,joins,target.resolve()),target,cwd=tmp)

    def report(done,total,phase):
        atomic_json(folder/'latent-progress.json',dict(done=done,total=total,native_tail=phase))
        print(phase,flush=True)

    if config['kind']=='latent_decode':
        paths = [base/'blobs'/x['blob'] for x in config['refs']]
        joins = overlaps(o,len(paths))
        report(0,1,'Decoding ordered H3 latents')
        decode(paths,joins,out)
        if out.suffix=='.safetensors':
            info=inspect_latent(out)
            if config.get('frames') and info['frames']!=config['frames']:
                raise ValueError('Merged latent timeline mismatch')
        report(1,1,'Decode complete')
        return out

    chain = o.get('latent_chain')
    lengths = window_lengths(config['frames'],o) if chain else [config['frames']]
    prompts = parts(config['prompt']) if chain else [config['prompt']]
    if len(prompts)==1:
        prompts *= len(lengths)
    if len(prompts)!=len(lengths):
        raise ValueError('Latent timeline changed after planning')
    anchor = o.get('window_overlap',39)
    paths = []
    identity = hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
    total = len(lengths)+1
    for i,(length,prompt) in enumerate(zip(lengths,prompts)):
        report(i,total,f'H3 latent {i+1}/{len(lengths)}')
        dest = work/f'{i:04}.safetensors'
        receipt = dest.with_suffix('.json')
        frames = length+(anchor if chain and i else 0)
        if not receipt.exists() and any(work.glob(f'{i+1:04}.json')):
            raise ValueError('A latent receipt is missing before a completed segment. Restore the original job files.')
        if receipt.exists():
            saved = json.loads(receipt.read_text(encoding='utf8'))
            if saved['identity']!=identity or not dest.is_file() or digest(dest)!=saved['sha256']:
                raise ValueError(f'Invalid committed latent {i+1}. Create a new draft to regenerate.')
        else:
            opts = dict(o)
            if chain:
                for k in ('window_frames','window_overlap','window_blend','window_rope'):
                    opts.pop(k,None)
                if not i and not o.get('initial_latent_id'):
                    opts.pop('prefix_noise_aug',None)
            task = dict(config,options=opts,frames=frames,prompt=prompt,
                        seed=(config['seed']+i)%2**32,output_ext='safetensors')
            cmd,pending = command(task,base,folder)
            text = work/f'{i:04}.txt'
            text.write_text(prompt,encoding='utf8')
            cmd[cmd.index('--prompt')+1] = '@'+str(text)
            if chain:
                cmd += ['--window-frames','0']
                if i:
                    suffix = ':no-audio' if o.get('audio')=='none' else ''
                    cmd += ['--extend',f'{paths[-1]}:{anchor}:tail{suffix}']
                elif o.get('initial_latent_id'):
                    source=base/'blobs'/config['asset_map'][o['initial_latent_id']]['blob']
                    suffix='' if config['initial_has_audio'] and o.get('audio')!='none' else ':no-audio'
                    cmd += ['--extend',f'{source}:39:tail{suffix}']
            launch(cmd,pending)
            info = inspect_latent(pending)
            if info['frames']!=frames or info['size']!=config['size']:
                raise ValueError('Unexpected H3 latent dimensions or frame count')
            if chain and info['audio']!=(o.get('audio')!='none'):
                raise ValueError('Unexpected audio layout in latent chain')
            os.replace(pending,dest)
            atomic_json(receipt,dict(identity=identity,sha256=digest(dest)))
        paths.append(dest)
    joins = [anchor]*(len(paths)-1)
    report(len(paths),total,'Stitching and decoding H3 latents')
    if o.get('keep_latent'):
        merged = work/'merged.safetensors'
        decode(paths,joins,merged)
        if inspect_latent(merged)['frames']!=config['frames']:
            raise ValueError('Merged latent timeline mismatch')
        paths,joins = [merged],[]
    decode(paths,joins,out)
    if o.get('keep_latent'):
        os.replace(merged,folder/'output.safetensors')
    report(total,total,'Decode complete')
    return out
