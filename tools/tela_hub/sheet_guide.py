"""Draw a grayscale placement guide with original geometric silhouettes. No artwork or ML dependencies."""
import math
import struct
import zlib


def png(geometry):
    width,height=geometry['canvas']
    if not 0<width*height<=32_000_000 or min(width,height)<=0:
        raise ValueError('Invalid layout canvas')
    rows=[bytearray(b'\xff'*width) for _ in range(height)]
    for panel in geometry['panels']:
        x,y,w,h=panel['rect']
        kind=panel['id']

        def oval(cx,cy,rx,ry,gray=202):
            for j in range(max(0,round(y+(cy-ry)*h)),min(height,round(y+(cy+ry)*h))):
                half=rx*w*math.sqrt(max(0,1-((j+.5-y-cy*h)/(ry*h))**2))
                a,b=max(0,round(x+cx*w-half)),min(width,round(x+cx*w+half))
                if b>a:rows[j][a:b]=bytes([gray])*(b-a)

        if panel.get('blank'):
            for j in range(max(y,0),min(y+h,height)):
                a,b=max(x,0),min(x+w,width)
                if b>a:rows[j][a:b]=b'\xef'*(b-a)
        elif kind.startswith('face_'):
            oval(.5,.96,.46,.17)
            oval(.5,.72,.135,.17)
            oval(.5,.405,.31,.35)
            if kind=='face_back':oval(.5,.375,.32,.34,185)
            else:
                direction=1 if kind.endswith('left') else -1 if kind.endswith('right') else 0
                offset=direction*(.18 if '3q' in kind else .29)
                oval(.5+offset,.46,.064,.046,188)
                for d in (-1,1):
                    if abs(offset)<.25 or d!=direction:oval(.5+offset+d*.106,.397,.032,.014,160)
        elif kind.startswith(('body_','clothing_')):
            side=kind=='body_left'
            # The compiler already narrows the side-view placement rectangle.
            w=max(w,int(h*(.17 if side else .28)))
            x=round((panel['bounds'][0]+panel['bounds'][2]-w)/2)
            if kind.startswith('body_'):
                oval(.5,.09,.255 if side else .176,.075)
                oval(.5,.17,.06,.05)
            oval(.5,.35,.275,.195)
            for d in (-1,1):
                ox=.5+d*(.045 if side else .145)
                oval(ox,.728,.152 if side else .116,.249)
                oval(ox+(.045 if side else 0),.96,.107,.024,190)
                oval(.5+d*(.035 if side else .323),.378,.092,.184,188)
            if side:oval(.74,.09,.075,.015)
            if kind=='body_front':
                for cx in (.44,.56):oval(cx,.082,.021,.004,150)
            if kind=='body_back':oval(.5,.082,.177,.071,178)
        else:
            for cx in (.28,.72):
                if kind=='hands':
                    oval(cx,.63,.136,.213)
                    for k in range(4):oval(cx+.072*(k-1.5),.373,.032,.19-.018*abs(k-1))
                    oval(cx+(.136 if cx<.5 else -.136),.531,.045,.114)
                else:
                    oval(cx,.466,.112,.214)
                    oval(cx,.676,.176,.127)
    def chunk(name,data):
        return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data))
    header=struct.pack('>IIBBBBB',width,height,8,0,0,0,0)
    raw=b''.join(b'\0'+line for line in rows)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',header)+chunk(b'IDAT',zlib.compress(raw,3))+chunk(b'IEND',b'')
