"""SAM3.1 keyword tracking in an isolated ComfyUI Python worker (never in Hub)."""
from __future__ import annotations
import argparse,json,os,re,sys
from pathlib import Path
for directory in (Path(__file__).resolve().parent,Path(__file__).resolve().parents[1]):
    if (directory/'quiet_process.py').is_file():sys.path.insert(0,str(directory));break
import quiet_process as subprocess


def scene_cuts(source,threshold=.27):
    args=['ffmpeg','-nostdin','-v','info','-threads','1','-i',str(source),'-vf',f"scale=320:-2,select='gt(scene,{threshold})',showinfo",'-an','-f','null','-']
    result=subprocess.run(args,capture_output=True,text=True,check=True)
    return {round(float(x)*24) for x in re.findall(r'pts_time:([0-9.]+)',result.stderr)}

def run(source,output,comfy_root,model_path,prompt='face',threshold=.5,chunk_frames=120,grow=16,shrink=12,*,resets=None):
    import av,numpy as np,torch
    import torch.nn.functional as F
    import cv2
    sys.path.insert(0,str(comfy_root));sys.argv=[sys.argv[0]]
    import folder_paths,comfy.sd,comfy.model_management as mm
    from comfy_extras.nodes_sam3 import SAM3_VideoTrack,SAM3_TrackToMask
    model_path=Path(model_path)
    if not model_path.is_file():raise ValueError('Missing SAM3.1 model: '+str(model_path))
    model,clip,_=comfy.sd.load_checkpoint_guess_config(str(model_path),output_vae=False,output_clip=True,embedding_directory=folder_paths.get_folder_paths('embeddings'))[:3]
    conditioning=clip.encode_from_tokens_scheduled(clip.tokenize(prompt))
    cuts=scene_cuts(source) if resets is None else set(resets);print('SAM3.1 scene resets:',sorted(cuts),flush=True)
    container=av.open(str(source));stream=container.streams.video[0];w,h=stream.width,stream.height
    scale=min(1,640/max(w,h));sw,sh=max(2,round(w*scale)),max(2,round(h*scale))
    static=Path(source).suffix.lower() in ('.png','.jpg','.jpeg','.webp','.bmp')
    pending=Path(output).with_name('mask.preparing'+Path(output).suffix)
    args=['ffmpeg','-nostdin','-v','error','-y','-f','rawvideo','-pixel_format','gray','-video_size',f'{w}x{h}','-framerate','24','-i','-','-an']
    args+=['-frames:v','1'] if static else ['-c:v','libx264','-threads','1','-preset','veryfast','-crf','0','-pix_fmt','yuv420p']
    writer=subprocess.Popen(args+[str(pending)],stdin=subprocess.PIPE)
    count=0;nonempty=0;batch=[];previous=None
    def flush(reset=False):
        nonlocal batch,previous,count,nonempty
        if not batch:return
        images=torch.from_numpy(np.stack(batch)).float().div_(255)
        with torch.inference_mode():
            track=SAM3_VideoTrack.execute(images,model,initial_mask=previous,conditioning=conditioning,detection_threshold=threshold,max_objects=1,detect_interval=1)[0]
            masks=SAM3_TrackToMask.execute(track,'0')[0].detach().cpu()
        previous=(masks[-1:]>0.3).float() if masks[-1].max()>.3 else None
        for mask in masks:
            raw=(F.interpolate(mask[None,None],size=(h,w),mode='bilinear',align_corners=False)[0,0].numpy()>.3).astype(np.uint8)*255
            if shrink:raw=cv2.erode(raw,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*shrink+1,2*shrink+1)))
            if grow:raw=cv2.dilate(raw,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*grow+1,2*grow+1)))
            if raw.any():nonempty+=1
            writer.stdin.write(raw.tobytes());count+=1
        print(f'SAM3.1 mask frames={count}, detected={nonempty}',flush=True)
        batch=[]
        if reset:previous=None
    try:
        for index,frame in enumerate(container.decode(stream)):
            if index in cuts:flush(True);previous=None
            batch.append(frame.reformat(width=sw,height=sh,format='rgb24').to_ndarray())
            if len(batch)>=chunk_frames:flush()
        flush();writer.stdin.close()
        if writer.wait():raise RuntimeError('SAM3 mask video encoding failed')
        if not count or not nonempty:raise ValueError('SAM3.1 found no matching target. Adjust the target text or detection threshold; no full-frame mask was substituted.')
        os.replace(pending,output)
        receipt={'frames':count,'detected_frames':nonempty,'scene_cuts':sorted(cuts),'prompt':prompt,'model':str(model_path),'width':w,'height':h}
        Path(output).with_suffix('.json').write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8')
        return receipt
    finally:
        container.close()
        if writer.poll() is None:writer.terminate();writer.wait()
        mm.unload_all_models()

def main():
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--comfy-root',type=Path,required=True);p.add_argument('--model',type=Path,required=True);p.add_argument('--prompt',default='face');p.add_argument('--threshold',type=float,default=.5);p.add_argument('--chunk-frames',type=int,default=120);p.add_argument('--grow',type=int,default=16);p.add_argument('--shrink',type=int,default=12)
    a=p.parse_args();print(json.dumps(run(a.source,a.output,a.comfy_root,a.model,a.prompt,a.threshold,a.chunk_frames,a.grow,a.shrink)),flush=True)
if __name__=='__main__':main()
