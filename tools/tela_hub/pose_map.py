"""Single-performer ViTPose preprocessing in the external worker Python."""
from pathlib import Path
import sys


def landmarks(image, session):
    import cv2
    import numpy as np
    h,w=image.shape[:2]
    scale=min(192/w,256/h)
    dx,dy=(192-w*scale)/2,(256-h*scale)/2
    bgr=cv2.warpAffine(image,np.float32([[scale,0,dx],[0,scale,dy]]),(192,256))
    x=bgr[:,:,::-1].astype(np.float32)/255
    x=(x-np.float32([.485,.456,.406]))/np.float32([.229,.224,.225])
    maps=session.run(None,{session.get_inputs()[0].name:x.transpose(2,0,1)[None]})[0][0]
    points=[]
    for heat in maps:
        v,u=np.unravel_index(heat.argmax(),heat.shape)
        px=(u+.5)*192/heat.shape[1]
        py=(v+.5)*256/heat.shape[0]
        points.append((round((px-dx)/scale),round((py-dy)/scale),float(heat[v,u])))
    return points


def render(image, points):
    import cv2
    import numpy as np
    h,w=image.shape[:2]
    joints=[points[i] for i in (0,0,6,8,10,5,7,9,12,14,16,11,13,15,2,1,4,3)]
    a,b=joints[2],joints[5]
    joints[1]=((a[0]+b[0])//2,(a[1]+b[1])//2,min(a[2],b[2]))
    def ok(j):
        x,y,confidence=joints[j]
        return confidence>=.25 and 0<=x<w and 0<=y<h
    if not ok(1) or sum(ok(j) for j in range(2,14))<4:
        raise ValueError('No reliable single-person skeleton. Use Ideogram outline or select another guide.')
    edges=[(1,2),(1,5),(2,3),(3,4),(5,6),(6,7),(1,8),(8,9),(9,10),(1,11),(11,12),(12,13),(1,0),(0,14),(14,16),(0,15),(15,17)]
    colors=cv2.cvtColor(np.uint8([[[i*10,255,255] for i in range(18)]]),cv2.COLOR_HSV2BGR)[0]
    canvas=np.zeros_like(image)
    r=max(3,round(max(w,h)/128))
    for i,(a,b) in enumerate(edges):
        if ok(a) and ok(b):cv2.line(canvas,joints[a][:2],joints[b][:2],(colors[i]*.65).tolist(),2*r,cv2.LINE_AA)
    for i,c in enumerate(colors):
        if ok(i):cv2.circle(canvas,joints[i][:2],r,c.tolist(),-1,cv2.LINE_AA)
    return canvas


def session(path):
    import onnxruntime as ort
    settings=ort.SessionOptions()
    settings.intra_op_num_threads=4
    return ort.InferenceSession(str(path),sess_options=settings,providers=['CPUExecutionProvider'])


if __name__=='__main__':
    import cv2
    import numpy as np
    source,model,output=map(Path,sys.argv[1:])
    image=cv2.imdecode(np.fromfile(source,np.uint8),cv2.IMREAD_COLOR)
    points=landmarks(image,session(model))
    cv2.imencode('.png',render(image,points))[1].tofile(output)
