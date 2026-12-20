"""Isolated FaceFix Pro worker. Only the machine's external Python imports CV/ML."""
import json,math,sys
from pathlib import Path
import cv2 as cv
import numpy as np


def detectors(root,identity):
    import onnxruntime as ort
    from insightface.model_zoo.retinaface import RetinaFace
    from insightface.model_zoo.arcface_onnx import ArcFaceONNX
    def load(cls,name):
        path=root/'models'/'insightface'/'models'/'antelopev2'/name
        if not path.is_file():raise ValueError('FaceFix Pro requires '+str(path))
        opts=ort.SessionOptions()
        opts.log_severity_level=3
        opts.intra_op_num_threads=4
        opts.inter_op_num_threads=1
        return cls(str(path),session=ort.InferenceSession(str(path),sess_options=opts,providers=['CPUExecutionProvider']))
    det=load(RetinaFace,'scrfd_10g_bnkps.onnx')
    det.prepare(0,input_size=(960,960),det_thresh=.48)
    return det,load(ArcFaceONNX,'glintr100.onnx') if identity else None


def scan(path,ref,root):
    from insightface.utils.face_align import norm_crop
    det,encoder=detectors(root,ref is not None)
    def feature(im,pts):
        x=encoder.get_feat(norm_crop(im,pts)).flatten()
        return x/max(np.linalg.norm(x),1e-8)
    if ref:
        image=cv.imdecode(np.fromfile(ref,np.uint8),cv.IMREAD_COLOR)
        boxes,points=det.detect(image)
        if not len(boxes):raise ValueError('No reference face. Use a closer portrait or center tracking.')
        target=feature(image,points[np.argmax((boxes[:,2]-boxes[:,0])*(boxes[:,3]-boxes[:,1]))])
    video=cv.VideoCapture(str(path))
    tracks=[]
    while True:
        ok,im=video.read()
        if not ok:break
        if len(tracks)%2:
            tracks.append([])
            continue
        h,w=im.shape[:2]
        boxes,points=det.detect(im)
        found=[]
        for b,p in zip(boxes[:8],points):
            x,y,r,t,conf=map(float,b)
            cx,cy=(x+r)/2,(y+t)/2
            if min(r-x,t-y)<18:continue
            sim=float(feature(im,p)@target) if ref and len(tracks)%6==0 else None
            found.append([cx,cy,r-x,t-y,round(sim,4) if sim is not None else None,round(conf,3)])
        tracks.append(found)
        if len(tracks)%48==1:print('Face detection',len(tracks),flush=True)
    video.release()
    return tracks


from contextlib import contextmanager
sys.path.insert(0,str(Path(__file__).parent))
import quiet_process as sp


@contextmanager
def writer(path,w,h,gray=False,crf=0):
    args=['ffmpeg','-v','error','-nostdin','-y','-f','rawvideo','-pix_fmt','gray' if gray else 'bgr24',
          '-s',f'{w}x{h}','-framerate','24','-i','-','-an','-vcodec','libx264','-preset','veryfast',
          '-threads','4','-crf',str(crf),'-pix_fmt','yuv420p',str(path)]
    with sp.Popen(args,stdin=sp.PIPE) as pipe:
        try:
            yield lambda frame:pipe.stdin.write(frame.tobytes())
        finally:
            pipe.stdin.close()
        if pipe.wait():raise ValueError('Video encoding failed: '+str(path))


def frame(video):
    ok,im=video.read()
    if not ok:raise ValueError('Unexpected end of clip')
    return im


def select_tracks(tracks,w,h,cuts,mode):
    # Follow consistent detections across the shot, including weak small faces
    # preceding a confident close-up. Never bridge scene changes.
    groups=[]
    for i,found in enumerate(tracks):
        if i in cuts:active=[]
        if i==0:active=[]
        active=[g for g in active if i-g[-1][0]<=4]
        used=set()
        for face in found:
            x,y,b,d=face[:4]
            def distance(g):
                a=g[-1][1]
                return math.hypot(x-a[0],y-a[1])/max(d,a[3])+abs(math.log(d/a[3]))
            candidates=[g for g in active if id(g) not in used and distance(g)<.95]
            if candidates:g=min(candidates,key=distance)
            else:
                g=[]
                groups.append(g)
                active.append(g)
            g.append((i,face))
            used.add(id(g))
    selected=[None]*len(tracks)
    scores=[-1]*len(tracks)
    for g in groups:
        if len(g)<min((len(tracks)+1)//2,3):continue
        similarity=np.percentile([f[4] for i,f in g if f[4] is not None] or [0],80)
        if mode=='reference' and similarity<.16:continue
        for i,f in g:
            center=1-abs(f[0]/w-.5)*2
            scale=min(f[3]/h,.5)
            score={'center':center+.25*scale,'largest':scale,'reference':similarity+.16*center+.2*scale}[mode]
            if score>scores[i]:
                selected[i]=(id(g),f)
                scores[i]=score
    runs=[]
    for i,pick in enumerate(selected):
        if pick is None:continue
        group,face=pick
        if not runs or runs[-1][0]!=group or i-runs[-1][1][-1][0]>4:
            runs.append((group,[]))
        run=runs[-1][1]
        if run:
            last,a=run[-1]
            for j in range(last+1,i):
                run.append((j,np.array(a[:4])+(np.array(face[:4])-a[:4])*(j-last)/(i-last)))
        run.append((i,face))
    for _,r in runs:
        last,face=r[-1]
        if last+1<len(tracks) and last+1 not in cuts:r.append((last+1,face))
    return [r for _,r in runs if len(r)>=min(len(tracks),4)]


def plan_parts(runs,w,h,scale):
    parts=[]
    for run in runs:
        boxes=np.array([f[:4] for _,f in run])
        coords=[]
        for j,(i,f) in enumerate(run):
            x,y,b,d=np.median(boxes[max(0,j-2):j+3],axis=0)
            side=int(min(w,h,max(64,round(scale*max(b,d)))))
            left=int(np.clip(round(x-side/2),0,w-side))
            top=int(np.clip(round(y-side/2),0,h-side))
            coords.append([i,left,top,side,*[(float(v)-o)/side for v,o in zip(f[:4],(left,top,0,0))]])
        # Balance clips to avoid tiny trailing jobs. H3 takes 5 + 17k frames.
        n=math.ceil(len(coords)/107)
        for k in range(n):
            section=coords[k*len(coords)//n:(k+1)*len(coords)//n]
            frames=5+17*max(0,math.ceil((len(section)-5)/17))
            parts.append(dict(coords=section,frames=frames,active=False))
    return parts


def track(folder,base,c,sam):
    import sam3_mask
    m=c['machine'];o=c['options'];root=Path(m['comfy_root'])
    video=folder/'canvas.prepared.mp4'
    cuts=sam3_mask.scene_cuts(video) if o['split_scenes'] else set()
    ref=base/'blobs'/c['images'][0]['blob'] if o['face_target']=='reference' else None
    tracks=scan(video,ref,root)
    w,h=map(int,c['size'].split('x'))
    if len(tracks)!=c['frames']:raise ValueError('Canvas frame count mismatch')
    runs=select_tracks(tracks,w,h,cuts,o['face_target'])
    parts=plan_parts(runs,w,h,o['crop_scale'])
    if not parts:raise ValueError('No stable target face. Try center tracking or another reference.')
    side=32*round(math.sqrt(o['crop_mp'])*32)
    plan=dict(parts=parts,side=side,cuts=sorted(cuts))
    (folder/'tracks.json').write_text(json.dumps(plan))
    print('FaceFix Pro crops',[(p['coords'][0][0],p['coords'][-1][0]) for p in parts],flush=True)
    resets=[];n=0;pos=0
    v=cv.VideoCapture(str(video))
    with writer(folder/'faces.mp4',side,side) as write:
        for part in parts:
            resets.append(n)
            for i,x,y,s,*_ in part['coords']:
                while pos<i:v.grab();pos+=1
                tile=frame(v)[y:y+s,x:x+s];pos+=1
                write(cv.resize(tile,(side,side),interpolation=cv.INTER_LANCZOS4))
                n+=1
    v.release()
    sam3_mask.run(folder/'faces.mp4',folder/'sam.mp4',root,sam,o['mask_prompt'],o['sam3_threshold'],
                  chunk_frames=48,shrink=4,grow=8,resets=resets)
    masks=cv.VideoCapture(str(folder/'sam.mp4'))
    tiles=cv.VideoCapture(str(folder/'faces.mp4'))
    good=0
    for index,part in enumerate(parts):
        path=folder/str(index);path.mkdir(exist_ok=True)
        with writer(path/'crop.mp4',side,side) as write,writer(path/'mask.mp4',side,side,True) as mask:
            for i,x,y,s,cx,cy,b,d in part['coords']:
                im=frame(tiles)
                raw=cv.cvtColor(frame(masks),cv.COLOR_BGR2GRAY)
                limit=np.zeros_like(raw)
                cv.ellipse(limit,(round(cx*side),round(cy*side)),(round(.61*b*side),round(.59*d*side)),0,0,360,255,-1)
                raw=cv.bitwise_and(cv.threshold(raw,127,255,cv.THRESH_BINARY)[1],limit)
                if cv.countNonZero(raw)<.18*b*d*side*side:raw.fill(0)
                else:
                    good+=1
                    part['active']=True
                    radius=round(side*.03125)
                    raw=cv.dilate(raw,cv.getStructuringElement(cv.MORPH_ELLIPSE,(2*radius+1,)*2))
                write(im);mask(raw)
            for _ in range(part['frames']-len(part['coords'])):write(im);mask(raw)
    masks.release();tiles.release()
    print('FaceFix Pro usable masks',good,'/',len(tracks),flush=True)
    if not good:raise ValueError('No SAM3 masks overlapped the selected face')
    plan['masked']=good
    (folder/'tracks.json').write_text(json.dumps(plan))


def enhance(folder,c,plan):
    import importlib,torch
    root=Path(c['machine']['comfy_root'])
    sys.path[:0]=[str(root),str(root/'custom_nodes')]
    sys.argv=sys.argv[:1]
    plugin=importlib.import_module('ComfyUI-VOSR2.nodes_vosr')
    model=plugin.loader.load_vosr2('VOSR2','default')
    side=plan['side']
    with torch.inference_mode():
        for i,p in enumerate(plan['parts']):
            if not p['active']:continue
            path=folder/str(i)
            vid=cv.VideoCapture(str(path/'result.mp4'))
            with writer(path/'detail.mp4',side,side,crf=12) as write:
                for weight in p['weights']:
                    tile=frame(vid)
                    if not weight:
                        write(tile)
                        continue
                    rgb=cv.cvtColor(tile,cv.COLOR_BGR2RGB)
                    im=torch.from_numpy(rgb).float().div_(255).unsqueeze(0)
                    out=plugin.run_vosr2(model,im,1,c['seed'],'wavelet',512,32,1024,32)
                    write(cv.cvtColor(out[0].clamp(0,1).mul(255).byte().cpu().numpy(),cv.COLOR_RGB2BGR))
            vid.release()


def merge(folder,base,c,plan):
    o=c['options'];preview=o['preview_only']
    video=cv.VideoCapture(str(folder/'canvas.prepared.mp4'))
    w,h=map(int,c['size'].split('x'));side=plan['side']
    pos=0
    fw,fh=map(int,c['final_size'].split('x'))
    px,py=(w-fw)//2,(h-fh)//2
    applied=False
    blank=np.zeros((fh,fw),np.uint8)
    with writer(folder/'merged.mp4',fw,fh,crf=14) as emit,writer(folder/'mask.mp4',fw,fh,True) as write_mask:
        def write(im):emit(im[py:py+fh,px:px+fw])
        for index,p in enumerate(plan['parts']):
            path=folder/str(index)
            masks=cv.VideoCapture(str(path/'mask.mp4'))
            result=None
            if not preview and p['active']:
                result=cv.VideoCapture(str(path/('detail.mp4' if o['vosr2'] else 'result.mp4')))
            for (i,x,y,s,*_),weight in zip(p['coords'],p['weights'],strict=True):
                while pos<i:write(frame(video));write_mask(blank);pos+=1
                im=frame(video);pos+=1
                raw=frame(masks)[:,:,0]
                if weight<1:raw=np.rint(raw*weight).astype(np.uint8)
                applied=applied or raw.any()
                region=im[y:y+s,x:x+s]
                full=np.zeros((h,w),np.uint8)
                full[y:y+s,x:x+s]=cv.resize(raw,(s,s))
                write_mask(full[py:py+fh,px:px+fw])
                if preview:
                    overlay=region.copy()
                    overlay[cv.resize(raw,(s,s))>0]=(86,28,255)
                    cv.addWeighted(region,1-.5*weight,overlay,.5*weight,0,region)
                    cv.rectangle(im,(x,y),(x+s-1,y+s-1),(37,222,255),3)
                elif result is not None:
                    tile=frame(result)
                    if raw.max()>0:
                        alpha=raw.astype(np.float32)/255
                        if o['blend_px']:
                            alpha=cv.GaussianBlur(alpha,(0,0),o['blend_px']/3)
                        a=cv.resize(alpha,(s,s))[:,:,None]
                        rgb=cv.resize(tile,(s,s),interpolation=cv.INTER_AREA if s<side else cv.INTER_CUBIC)
                        region[:]=np.rint(region*(1-a)+rgb*a).clip(0,255).astype(np.uint8)
                write(im)
            masks.release()
            if result is not None:result.release()
        while pos<c['frames']:write(frame(video));write_mask(blank);pos+=1
    video.release()
    if not applied:raise ValueError('No usable masks below the specified face height')
    args=['ffmpeg','-nostdin','-v','error','-y','-i',str(folder/'merged.mp4')]
    if o['audio']=='forced':
        audio=sp.check_output(['ffprobe','-v','error','-select_streams','a:0','-show_entries','stream=codec_name',
                               '-of','csv=p=0',str(base/'blobs'/c['source']['blob'])]).strip()
        args+=['-i',str(base/'blobs'/c['source']['blob']),'-map','0:v','-map','1:a:0']
        args+=['-c:a','copy'] if audio==b'aac' else ['-c:a','aac','-b:a','192k']
    sp.run(args+['-c:v','copy','-movflags','+faststart',str(folder/'native.pending.mp4')],check=True)


if __name__=='__main__':
    folder,base=map(Path,sys.argv[1:3])
    config=json.loads((folder/'config.json').read_text(encoding='utf8'))
    action=sys.argv[3]
    if action=='track':track(folder,base,config,sys.argv[4])
    else:
        plan=json.loads((folder/'composite.json').read_text())
        if action=='enhance':enhance(folder,config,plan)
        elif action=='merge':merge(folder,base,config,plan)
