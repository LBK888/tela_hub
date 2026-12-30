"""Compile ordered prompts for Tela's native H3 context windows (24 fps)."""
import math
import re

SEPARATOR = '\n||\n'
HEADER = re.compile(r'(?im)^[ \t]*\[chunk[ \t]+(\d+)\][ \t]*\r?$')


def parts(text):
    """Keep native single-paragraph pipes and multiline double pipes distinct."""
    if re.search(r'(?<=\s)\|\|(?=\s)', text):
        return [p.strip() for p in re.split(r'(?<=\s)\|\|(?=\s)',text)]
    if '\n' not in text and '\r' not in text and ' | ' in text:
        return [p.strip() for p in text.split(' | ')]
    return [text]


def window_lengths(frames,options):
    """Net new frames per window. Tela aligns the last window to the clip end."""
    width=int(options.get('window_frames',0))
    overlap=int(options.get('window_overlap',0))
    if not width or frames<5 or (frames-5)%17:
        raise ValueError('Window prompts need explicit window_frames and a 5 + 17k frame count')
    if options.get('latent_chain'):
        if width>frames or width<5 or (width-5)%17:
            raise ValueError('Each H3 latent needs 5 + 17k frames')
        lengths=options.get('latent_lengths')
        if lengths is None and width==frames:return [frames]
        audio=options.get('audio','generate')!='none'
        start,stride=(39,51) if audio else (5,17)
        if overlap<start or (overlap-start)%stride or width<=overlap:
            raise ValueError(f'Use {start} + {stride}k latent overlap frames, shorter than the segment')
        if lengths is not None:
            if (not isinstance(lengths,list) or not lengths or any(type(n)!=int for n in lengths)
                or sum(lengths)!=frames or lengths[0]<=overlap or (lengths[0]-5)%17
                or any(n<=0 or n%17 for n in lengths[1:])
                or max([lengths[0]]+[overlap+n for n in lengths[1:]])!=width):
                raise ValueError('Invalid latent scene timeline')
            return lengths.copy()
        step=width-overlap
        full,last=divmod(frames-width,step)
        return [width]+[step]*full+([last] if last else [])
    # H3 encodes the first 5 frames as 2 tokens and each subsequent 17 as 5.
    tokens=2+5*max(2,(width-5+8)//17)
    first=5+17*((tokens-2)//5)
    if frames<=first:return [frames]
    if overlap:
        held=max(5,min(tokens-5,round(overlap*5/17)))
        stride=max(5,min(tokens-5,((tokens-held+2)//5)*5))
    else:
        stride=tokens-12 if tokens>=27 else 15 if tokens==22 else max(5,((tokens-7)//5)*5)
    step=stride//5*17
    full,last=divmod(frames-first,step)
    return [first]+[step]*full+([last] if last else [])


def memory_context(machine,images,sources):
    health=machine.get('health') or {}
    if machine.get('transport')=='local' and not health.get('gpu_total_mib'):
        from .agent import gpu_capacity
        health={**health,**gpu_capacity()}
    capacity=health.get('gpu_total_mib')
    source='gpu'
    if not capacity and health.get('unified_total_mib'):
        # Leave the OS and other processes a quarter of unified memory.
        capacity=health['unified_total_mib']*.75
        source='unified'
    if not capacity:
        # Older agent checks recorded only free memory. Do not size a remote job
        # from the Hub host's GPU, or mistake a busy device for a tiny GPU.
        source='fallback'
    # Reference sizes match native_configs' 0.92 MP sheets and 0.28 MP guides.
    ref_tokens=len(images)*math.ceil(920000/1024)
    for clip in sources:
        seconds=float(clip.get('info',{}).get('format',{}).get('duration') or 5)
        ref_tokens+=math.ceil(280000/1024)*(2+5*math.ceil(max(0,seconds*24-5)/17))
    return dict(capacity_gb=capacity/1024 if capacity else None,memory_source=source,ref_tokens=ref_tokens)


def budget_gb(value):
    if value is None or value=='auto':return None
    m=re.fullmatch(r'(\d+(?:\.\d+)?)(gb|mb)',str(value).lower())
    if not m or float(m[1])<=0:raise ValueError('Long Video vram_budget must be auto, Ngb or Nmb')
    return float(m[1])/(1024 if m[2]=='mb' else 1)


def window_limit(size,context,cap):
    """Estimate a planning ceiling, not a guarantee of native peak allocation."""
    capacity=context['capacity_gb']
    gb=min(capacity,cap) if cap and capacity else cap or capacity or 12
    w,h=map(int,size.split('x'))
    patches=(w//32)*(h//32)
    # Native H3 pack.cpp estimate: 2960 MiB + 78 KiB per token. Keep additional
    # headroom for resident weights (which Tela can offload) and CUDA context.
    resident=min(16,gb*.40,max(0,gb-5.5))
    available=(gb-resident)*1024-450-2960
    tokens=available*1024/78-context['ref_tokens']-256
    # Two audio streams, 5/3 ticks per frame. Each 17-frame block adds 5 video tokens.
    blocks=math.floor((tokens-3*patches-2*5*5/3)/(5*patches+2*17*5/3))
    return gb,5+17*max(2,blocks)


def balanced_windows(frames,limit,target=None,required=None):
    """Search actual H3 spans. Matching the last stride avoids an oversized final overlap."""
    if not 5<=frames<=14400 or (frames-5)%17:
        raise ValueError('Long Video needs 5 + 17k frames up to 14400')
    if target is not None and (type(target)!=int or target<1):
        raise ValueError('target_segments must be a positive integer')
    if required and target and required!=target:
        raise ValueError(f'The script has {required} blocks. Match target_segments or leave it blank.')
    # Use a roughly five-second beat in auto mode. A scripted count is exact.
    goal=required or min(target or max(1,round(frames/120)),max(1,(frames-22)//17))
    minimum=max(1,math.ceil((frames-22)/(limit-22)))
    # Judge count errors relative to the feasible length. On a long clip an
    # extra window is preferable to a single sliver of new footage at the end.
    weight=min(.95,6/max(goal,minimum)) if target else min(.45,2/max(goal,minimum))
    best=None
    if frames<=limit and not required:
        best=(abs(goal-1)*2,frames,0,1)
    for width in range(39,min(limit,frames-1)+1,17):
        # 5+17k overlap maps exactly to an integral latent stride. Keep at
        # least one block of context, without spending most of a window on history.
        for overlap in range(22,min(90,max(22,(width+5)//2))+1,17):
            step=width-overlap
            count=1+(frames-width+step-1)//step
            if required and count!=required:continue
            last=frames-width-(count-2)*step
            mean=frames/count
            spread=(width-last)/mean
            tail=max(0,.75-last/mean)
            # In automatic mode, trade additional windows for a usable ending
            # when a small GPU forces an especially short stride.
            short_end=0 if target else 6*max(0,.62-last/mean)
            cost=(abs(count-goal)*weight+spread+2*tail+short_end+
                  .08*abs(overlap-39)/39)
            candidate=(cost,width,overlap,count)
            if best is None or candidate<best:best=candidate
    if not best:
        raise ValueError(f'Cannot fit {required} scripted windows in {frames} frames with a {limit}-frame '
                         'window limit. Adjust the script, resolution or VRAM budget.')
    _,width,overlap,count=best
    return width,overlap,count


def configure_windows(config,context):
    """Freeze one schedule shared by the draft, VLM and native renderer."""
    options=config['options']
    cap=budget_gb(options.get('vram_budget'))
    gb,limit=window_limit(config['size'],context,cap)
    text=config['prompt']
    scripted=len(HEADER.findall(text)) or len(parts(text))
    target=context.get('target_segments')
    if options.get('latent_chain'):
        # A shorter last render keeps the overlap fixed, including stereo tick alignment.
        frames=config['frames']
        overlap=39 if options.get('audio','generate')!='none' else 22
        goal=scripted if scripted>1 else target or max(1,round(frames/120))
        if type(goal)!=int or goal<1 or target is not None and (type(target)!=int or target<1 or scripted>1 and target!=scripted):
            raise ValueError('Use a positive target matching the number of scripted segments')
        candidates=[]
        if frames<=limit and scripted==1:candidates.append((abs(goal-1),0,frames,1))
        for w in range(overlap+17,min(frames,limit+1),17):
            stride=w-overlap
            n=1+math.ceil((frames-w)/stride)
            if scripted>1 and scripted!=n:continue
            candidates.append((abs(goal-n),(w+(n-1)*stride-frames)/stride,w,n))
        if not candidates:
            raise ValueError('Cannot fit the latent segments. Adjust duration, VRAM or scripted count.')
        _,_,width,count=min(candidates)
        if count==1:overlap=0
    else:
        width,overlap,count=balanced_windows(config['frames'],limit,target,scripted if scripted>1 else None)
    options.update(window_frames=width,window_overlap=overlap)
    config['window_planning']=dict(context,budget_gb=gb,limit_frames=limit,
                                   adjusted=target is not None and count!=target)


def compile_prompt(text,frames,options,expected=None):
    """Expand shared text once per beat. Never silently repeat or drop a scripted beat."""
    headers=list(HEADER.finditer(text))
    if len(headers)!=len(re.findall(r'(?i)\[chunk\s+\d+\]',text)):
        raise ValueError('Put each [Chunk N] header on its own line')
    if '||' in re.sub(r'(?<=\s)\|\|(?=\s)','',text):
        raise ValueError('Surround each || separator with spaces or newlines')
    if headers:
        shared=text[:headers[0].start()].strip()
        if re.search(r'<d>',shared,re.I):
            raise ValueError('Place dialogue inside its specific [Chunk N] block')
        beats=[]
        for i,h in enumerate(headers):
            body=text[h.end():headers[i+1].start() if i+1<len(headers) else None].strip()
            if int(h[1])!=i+1 or not body or '||' in body or '||' in shared:
                raise ValueError('Use consecutive nonempty [Chunk 1], [Chunk 2] blocks without ||')
            beats.append((shared+'\n'+body).strip())
        text=SEPARATOR.join(beats)
    beats=parts(text)
    if expected and len(beats)!=expected:
        raise ValueError(f'Keep all {expected} story prompts separated by ||')
    if headers or len(beats)>1:
        lengths=window_lengths(frames,options)
        if len(beats)!=len(lengths) or not all(beats):
            raise ValueError(f'Long Video needs {len(lengths)} nonempty window prompts for {frames} frames, got {len(beats)}')
    return text


def window_plan(config):
    """Describe the actual timeline without changing old dispatched snapshots."""
    if config['kind']!='native_long_video' or config.get('comfy'):
        return None
    try:
        lengths=window_lengths(config['frames'],config['options'])
    except (KeyError,ValueError,TypeError):
        return None  # Historical renders can use a different frame grid.
    beats=parts(config['prompt'])
    return dict(latent_chain=bool(config['options'].get('latent_chain')),frames=lengths,prompts=len(beats),shared=len(beats)<len(lengths),
                count=len(lengths),window_frames=config['options']['window_frames'],
                window_overlap=config['options'].get('window_overlap',0),**config.get('window_planning',{}))


def latent_scene_geometry(segments):
    """Preserve each beat's duration on the H3 grid, with one shared 39-frame tail."""
    lengths=[]
    elapsed=0.
    for segment in segments:
        seconds=float(segment['seconds'])
        if not math.isfinite(seconds) or seconds<=0:raise ValueError('Invalid scene duration')
        elapsed+=seconds*24
        offset=39 if not lengths else 0
        lengths.append(offset+17*max(1,round((elapsed-sum(lengths)-offset)/17)))
    if sum(lengths)>14400:raise ValueError('Split scenes longer than 14400 frames')
    return sum(lengths),dict(window_frames=max([lengths[0]]+[39+n for n in lengths[1:]]),
                             window_overlap=39,window_blend='pin',window_rope='local',latent_lengths=lengths)


def scene_geometry(segments):
    """Fit one beat per pinned window, snapping the mean duration to H3's grid."""
    n=len(segments)
    total=sum(float(s['seconds']) for s in segments)*24
    overlap=39
    step=17*max(1,round((total-overlap)/(17*n)))
    width=step+overlap
    frames=step*n+overlap
    if frames>14400:
        raise ValueError('Continuous scene exceeds 14400 frames. Split it into shorter scenes.')
    return frames,dict(window_frames=width,window_overlap=overlap,window_blend='pin',window_rope='local')
