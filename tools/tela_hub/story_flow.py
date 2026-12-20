"""Ordered story jobs. Only explicit automatic runs may advance unchanged drafts."""
import json
import re
import threading
import time
from pathlib import Path
import quiet_process as subprocess
from . import bridge,stories
from .core import identifier,encode,END,media_info
from .artifacts import result_path,verified
from .transport import freeze_bundle

def runs(h):
    with h.db() as db:
        return [dict(json.loads(r['data']),id=r['id'],batch=r['batch'],phase=r['phase']) for r in
                db.execute('SELECT * FROM story_runs ORDER BY updated DESC LIMIT 100')]


def start(h,a):
    selected=stories.fetch(h,a['ids']) if a.get('ids') else []
    if not selected and not a.get('project'):raise ValueError('Choose stories or a VAP project')
    if a.get('project') and selected:raise ValueError('Import an existing project separately')
    if len(selected)>500:raise ValueError('At most 500 segments per run')
    if a.get('enhance') or a.get('auto'):h.vlm_machine(a['machine'])
    else:h.machine(a['machine'])
    key=identifier()
    name=a.get('name') or (selected[0]['name'] if selected else 'VAP')
    a=dict(a,name=name)
    data=dict(name=name,project=a.get('project'),stories=[s['id'] for s in selected],auto=a.get('auto') is True)
    with h.db(True) as db:
        db.execute('INSERT INTO story_runs VALUES(?,NULL,?,?,?)',(key,'planning',encode(data),time.time()))
    threading.Thread(target=prepare,args=(h,key,a,selected,data),daemon=True,name='story-'+key).start()
    return dict(id=key)


def adjacent(story,tail):
    """Carry staging across boundaries without replaying another segment's words."""
    text=re.sub(r'<d>.*?</d>','',story['positive'],flags=re.S)
    text=re.split(r'(?im)^overall_soundscape:',text)[0]
    text=re.split(r'(?im)^(?:detailed_description|integrated_multimodal_description):',text)[-1].strip()
    return text[-450:] if tail else text[:450]


def prepare(h,key,a,selected,data):
    def record(phase):
        with h.db(True) as db:
            db.execute('UPDATE story_runs SET phase=?,data=?,updated=? WHERE id=?',(phase,encode(data),time.time(),key))
    def checkpoint(pid):
        data['project']=pid
        record('blueprint')
    try:
        if a.get('project') or a.get('write'):
            selected=bridge.storyboard(a,selected,checkpoint)
            with h.db(True) as db:
                for part in selected:part['id']=stories.insert(db,part)
        record('binding')
        imgs,voices=bridge.cast(h,a.get('characters',[]),a.get('use_voice',False))
        pairs=list(zip(imgs,voices))
        images=list(dict.fromkeys(imgs+a.get('images',[])))
        voices=list(dict.fromkeys(voices+a.get('voices',[])))
        sources=a.get('sources',[])
        kind='multi_reference' if images or voices or sources else 'pi_video'
        machine=h.machine(a['machine'])
        machine={k:v for k,v in machine.items() if k not in ('checked','paused','health')}
        machine['bundle']=freeze_bundle(h.data)
        configs=[]
        for i,s in enumerate(selected):
            request=dict(machine=a['machine'],kind=kind,images=images,voices=voices,sources=sources,
                         seconds=s['seconds'],aspect_ratio=a.get('aspect_ratio','9:16'),megapixels=a.get('megapixels',1.2),
                         prompt=s['positive'],options={'audio':'generate'},comfy=a.get('comfy'))
            c,=h.native_configs(request,machine)
            roles=[dict(picture=images.index(img)+1,name=c['asset_map'][img]['name'].rsplit('_',1)[0],
                        voice=voices.index(voice)+1) for img,voice in pairs]
            c['story_ref']=dict(id=s['id'],name=s['name'],seconds=s['seconds'],negative=s.get('negative',''),
                                previous=adjacent(selected[i-1],True) if i else '',
                                following=adjacent(selected[i+1],False) if i+1<len(selected) else '',
                                cast=roles,index=i+1)
            configs.append(c)
        b=h.save_native_batch(dict(machine=a['machine'],kind=kind,name=a['name']),configs)
        with h.db(True) as db:
            db.execute('UPDATE story_runs SET batch=? WHERE id=?',(b['id'],key))
        if a.get('enhance') or data['auto']:
            enhanced=h.enhance(b['id'],route='scene',brief=a.get('brief',''),auto_apply=True)
            data['enhancement']=enhanced['id']
            data['targets']=[j['id'] for j in b['jobs']]
            record('enhancing')
        else:record('review')
    except Exception as exc:
        data['error']=str(exc)
        record('attention')


def step(h):
    with h.db() as db:
        active=list(db.execute("SELECT * FROM story_runs WHERE phase IN ('enhancing','rendering','review') OR (phase='attention' AND batch IS NOT NULL AND batch IN (SELECT id FROM batches WHERE status IN ('running','queued','succeeded')))"))
    for run in active:
        data=json.loads(run['data'])
        b=h.batch(run['batch'])
        phase=run['phase']
        if b['deleted'] or b['status']=='cancelled':phase='cancelled'
        elif b['status']=='succeeded':phase='joining' if data['auto'] else 'ready'
        elif b['status']=='failed':phase='attention'
        elif b['status']!='draft':phase='rendering'
        elif phase=='enhancing':
            workers=h.batch(data['enhancement'])
            if workers['status'] not in END:continue
            phase='review'
            if data['auto']:
                with h.db(True) as db:
                    rows=list(db.execute("""SELECT j.id,e.applied,e.revision,j.revision current,w.batch worker,j.status
                         FROM jobs j LEFT JOIN enhancements e ON e.target=j.id LEFT JOIN jobs w ON w.id=e.worker
                         WHERE j.batch=? ORDER BY j.position""",(b['id'],)))
                    if ([r['id'] for r in rows]==data['targets'] and all(
                            r['applied'] and r['revision']==1 and r['current']==2 and r['status']=='draft'
                            and r['worker']==workers['id'] for r in rows)
                            and db.execute("""UPDATE batches SET status='queued' WHERE id=? AND status='draft' AND deleted=0""",(b['id'],)).rowcount):
                        db.execute("UPDATE jobs SET status='queued',updated=? WHERE batch=?",(time.time(),b['id']))
                        phase='rendering'
                    else:
                        data['error']='Review edits or failed enhancements before rendering'
        if phase!=run['phase']:
            if phase in ('rendering','joining','ready'):data.pop('error',None)
            with h.db(True) as db:
                changed=db.execute('UPDATE story_runs SET phase=?,data=?,updated=? WHERE id=? AND phase=?',
                           (phase,encode(data),time.time(),run['id'],run['phase'])).rowcount
            if changed and phase=='joining':
                threading.Thread(target=finish,args=(h,run['id'],data),daemon=True).start()


def finish(h,key,data):
    try:
        data.update(join(h,key))
    except Exception as exc:
        data['error']=str(exc)
    with h.db(True) as db:
        db.execute("UPDATE story_runs SET phase='ready',data=?,updated=? WHERE id=?",(encode(data),time.time(),key))


def recover(h):
    # Do not repeat an LLM request if a previous server stopped before recording the reply.
    with h.db(True) as db:
        db.execute("UPDATE story_runs SET phase='rendering' WHERE phase='joining'")
        db.execute("""UPDATE story_runs SET phase='attention',data=json_set(data,'$.error',?)
                   WHERE phase IN ('planning','blueprint','binding')""",
                   ('Interrupted. Check the Vid Auto Prompt project or existing draft before restarting.',))


def join(h,key):
    """Cut together verified MP4 segments without altering audio or inventing gaps."""
    with h.db() as db:
        row=db.execute('SELECT batch FROM story_runs WHERE id=?',(key,)).fetchone()
    if not row or not row[0]:raise ValueError('No story batch')
    b=h.batch(row[0])
    if b['status']!='succeeded':raise ValueError('Finish all story jobs first')
    root=h.data/'results'
    paths=[]
    signature=None
    for j in b['jobs']:
        p=result_path(h.data,j['id'],'output.mp4')
        meta=(j.get('remote') or {}).get('files',{}).get('output.mp4')
        if j['status']!='succeeded' or not meta or not verified(p,meta):raise ValueError('Incomplete story')
        sig=[[s.get(k) for k in ('codec_name','width','height','sample_rate','channels','time_base')] for s in media_info(p)['streams']]
        if signature and sig!=signature:raise ValueError('Segment formats differ. Keep individual outputs')
        signature=sig
        paths.append("file '"+p.name+"'")
    target=root/('story_'+key+'.mp4')
    if not target.exists():
        import tempfile
        with tempfile.TemporaryDirectory(dir=root) as temp:
            out=Path(temp)/'story.mp4'
            with tempfile.NamedTemporaryFile(dir=root,mode='w',encoding='utf8',suffix='.txt',delete=False) as f:
                listing=Path(f.name)
                f.write('\n'.join(paths)+'\n')
            try:
                result=subprocess.run(['ffmpeg','-nostdin','-v','error','-f','concat','-safe','1','-i',listing.name,
                            '-c','copy','-movflags','+faststart',str(out)],cwd=root,capture_output=True)
                if result.returncode:raise ValueError(result.stderr.decode(errors='replace')[-1000:])
            finally:
                listing.unlink(missing_ok=True)
            media_info(out)
            out.replace(target)
    return dict(path=str(target),url='/media/story/'+key)
