"""Ordered story jobs. Only explicit automatic runs may advance unchanged drafts."""
import json
import re
import threading
import time
from pathlib import Path
import quiet_process as subprocess
from . import bridge,stories,continuity
from .core import identifier,encode,END,media_info
from .artifacts import result_path,verified
from .transport import freeze_bundle

def runs(h):
    with h.db() as db:
        return [dict(json.loads(r['data']),id=r['id'],batch=r['batch'],phase=r['phase']) for r in
                db.execute('SELECT * FROM story_runs ORDER BY updated DESC LIMIT 100')]


def start(h,a):
    from .native_job import default_latent_chain
    for flag in ('continuous','latent_chain','keep_latent'):
        if type(a.get(flag,False))!=bool:raise ValueError(flag+' must be a boolean')
    if 'latent_chain' not in a and a.get('continuous',True) and not a.get('comfy'):
        a=dict(a,latent_chain=default_latent_chain(h.machine(a['machine'])))
    if a.get('initial_latent_id') and not a.get('latent_chain'):
        raise ValueError('Choose latent chaining to continue a saved scene')
    if a.get('latent_chain'):a=dict(a,continuous=True)
    if (a.get('keep_latent') or a.get('prefix_noise_aug')) and not a.get('continuous'):
        raise ValueError('Choose continuous Story mode for latent export or prefix noise')
    if a.get('continuous') and a.get('comfy'):
        raise ValueError('Continuous windows require native Tela. Disable the ComfyUI workflow.')
    selected=stories.fetch(h,a['ids']) if a.get('ids') else []
    cuts=a.get('cut_before',[])
    if not isinstance(cuts,list) or any(not isinstance(x,str) for x in cuts):
        raise ValueError('cut_before must contain story IDs')
    if cuts:
        if a.get('write') or a.get('project') or not a.get('continuous'):
            raise ValueError('Manual scene cuts apply to continuous library stories')
        if set(cuts)-{x['id'] for x in selected[1:]}:
            raise ValueError('Choose scene cuts from the second story onwards')
        selected=[dict(x,continuous=False) if x['id'] in cuts else x for x in selected]
    if not selected and not a.get('project'):raise ValueError('Choose stories or a VAP project')
    if a.get('project') and selected:raise ValueError('Import an existing project separately')
    if len(selected)>500:raise ValueError('At most 500 segments per run')
    if a.get('enhance') or a.get('auto'):h.vlm_machine(a['machine'])
    else:h.machine(a['machine'])
    key=identifier()
    name=a.get('name') or (selected[0]['name'] if selected else 'VAP')
    a=dict(a,name=name)
    data=dict(name=name,project=a.get('project'),stories=[s['id'] for s in selected],auto=a.get('auto') is True,
              continuous=a.get('continuous',False),latent_chain=a.get('latent_chain',False),
              keep_latent=a.get('keep_latent',False),cut_before=cuts)
    with h.db(True) as db:
        db.execute('INSERT INTO story_runs VALUES(?,NULL,?,?,?)',(key,'planning',encode(data),time.time()))
    threading.Thread(target=prepare,args=(h,key,a,selected,data),daemon=True,name='story-'+key).start()
    return dict(id=key)


def adjacent(story,tail):
    """Carry staging across boundaries without replaying another segment's words."""
    text=re.sub(r'<d>.*?</d>','',story['positive'],flags=re.S|re.I)
    text=re.split(r'(?im)^\s*(?:overall_soundscape|non_diegetic_music):',text)[0]
    text=re.split(r'(?im)^(?:detailed_description|integrated_multimodal_description):',text)[-1].strip()
    return text[-450:] if tail else text[:450]


def scene_groups(selected,continuous):
    groups=[]
    for s in selected:
        if not continuous or not groups or not s.get('continuous',True):
            groups.append([])
        groups[-1].append(s)
    return groups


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
        data['stories']=[s['id'] for s in selected]
        imgs,voices=bridge.cast(h,a.get('characters',[]),a.get('use_voice',False))
        pairs=list(zip(imgs,voices))
        images=list(dict.fromkeys(imgs+a.get('images',[])))
        voices=list(dict.fromkeys(voices+a.get('voices',[])))
        if a.get('use_voice') and not a.get('voices'):
            from .packs import member
            for img in images:
                if img not in imgs and member(h.asset(img),'voice'):
                    voice=img+'~voice'
                    voices.append(voice)
                    pairs.append((img,voice))
        sources=a.get('sources',[])
        kind='native_long_video' if data['continuous'] else 'multi_reference' if images or voices or sources else 'pi_video'
        machine=h.machine(a['machine'])
        machine={k:v for k,v in machine.items() if k not in ('checked','paused','health')}
        machine['bundle']=freeze_bundle(h.data)
        configs=[]
        i=0
        for group in scene_groups(selected,data['continuous']):
            s=group[0]
            request=dict(machine=a['machine'],kind=kind,images=images,voices=voices,sources=sources,
                         seconds=s['seconds'],aspect_ratio=a.get('aspect_ratio','9:16'),megapixels=a.get('megapixels',1.2),
                         prompt=s['positive'],options={'audio':'generate'},comfy=a.get('comfy'),
                         pack_voice=a.get('use_voice',False))
            if data['continuous']:
                if any(len(continuity.parts(x['positive']))!=1 or continuity.HEADER.search(x['positive']) for x in group):
                    raise ValueError('Use one prompt per story entry. Remove nested window delimiters.')
                geometry=continuity.latent_scene_geometry if data.get('latent_chain') else continuity.scene_geometry
                frames,options=geometry(group)
                if not i and a.get('initial_latent_id'):options['initial_latent_id']=a['initial_latent_id']
                request.update(frames=frames,seconds=frames/24,prompt=continuity.SEPARATOR.join(x['positive'] for x in group))
                request['options'].update(options)
                request['options']['latent_chain']=data['latent_chain']
                for field in ('keep_latent','prefix_noise_aug'):
                    if a.get(field):request['options'][field]=a[field]
            c,=h.native_configs(request,machine)
            if configs and a.get('initial_latent_id'):
                for field in ('size','final_size','megapixels','aspect_ratio'):c[field]=configs[0][field]
            roles=[dict(picture=images.index(img)+1,name=h.asset(img)['name'] if voice.endswith('~voice') else c['asset_map'][img]['name'].rsplit('_',1)[0],
                        voice=voices.index(voice)+1) for img,voice in pairs]
            end=i+len(group)
            c['story_ref']=dict(id=s['id'],name=s['name'],seconds=c['seconds'],negative=s.get('negative',''),
                                previous=adjacent(selected[i-1],True) if i and s.get('continuous',True) else '',
                                following=adjacent(selected[end],False) if end<len(selected) and selected[end].get('continuous',True) else '',
                                cast=roles,index=i+1,canon=s.get('canon',{}))
            if data['continuous']:
                c['story_windows']=[{k:x.get(k,'') for k in ('id','name','seconds','negative')} for x in group]
            i=end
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
    """Keep video packets intact and align audio to exact video boundaries."""
    from fractions import Fraction
    import shutil
    with h.db() as db:
        row=db.execute('SELECT batch FROM story_runs WHERE id=?',(key,)).fetchone()
    if not row or not row[0]:raise ValueError('No story batch')
    b=h.batch(row[0])
    if b['status']!='succeeded':raise ValueError('Finish all story jobs first')
    root=h.data/'results'
    paths=[]
    signature=None
    elapsed=Fraction(0)
    for j in b['jobs']:
        p=result_path(h.data,j['id'],'output.mp4')
        meta=(j.get('remote') or {}).get('files',{}).get('output.mp4')
        if j['status']!='succeeded' or not meta or not verified(p,meta):raise ValueError('Incomplete story')
        streams=media_info(p)['streams']
        video=next(s for s in streams if s['codec_type']=='video')
        audio=next((s for s in streams if s['codec_type']=='audio'),None)
        sig=[[s.get(k) for k in ('codec_name','width','height','sample_rate','channels','time_base')] for s in streams]
        if signature and sig!=signature:raise ValueError('Segment formats differ. Keep individual outputs')
        signature=sig
        # MP4 container durations include AAC encoder padding. Round cumulative
        # video timestamps once to the concat demuxer's microsecond time base.
        duration=int(video['duration_ts'])*Fraction(video['time_base'])
        micros=round((elapsed+duration)*1_000_000)-round(elapsed*1_000_000)
        paths.append(f"file '{p.name}'\nduration {micros/1_000_000:.6f}")
        elapsed+=duration
    target=root/('story_'+key+'.mp4')
    if not target.exists():
        import tempfile
        with tempfile.TemporaryDirectory(dir=root) as temp:
            out=Path(temp)/'story.mp4'
            if len(paths)==1:
                shutil.copyfile(p,out)
                out.replace(target)
                return dict(path=str(target),url='/media/story/'+key)
            audio_args=['-an']
            if audio:
                samples=round(elapsed*int(audio['sample_rate']))
                # Drop AAC priming packets at each cut and encode one continuous track.
                audio_args=['-map','0:a:0','-af','aselect=concatdec_select,'
                            'aresample=async=1:first_pts=0:min_hard_comp=0.001,'
                            f'apad,atrim=end_sample={samples}','-c:a','aac','-b:a','192k']
            with tempfile.NamedTemporaryFile(dir=root,mode='w',encoding='utf8',suffix='.txt',delete=False) as f:
                listing=Path(f.name)
                f.write('\n'.join(paths)+'\n')
            try:
                result=subprocess.run(['ffmpeg','-nostdin','-v','error','-copyts','-f','concat','-safe','1',
                            '-segment_time_metadata','1','-i',listing.name,'-map','0:v:0','-c:v','copy',
                            *audio_args,'-avoid_negative_ts','disabled','-movflags','+faststart',str(out)],cwd=root,capture_output=True)
                if result.returncode:raise ValueError(result.stderr.decode(errors='replace')[-1000:])
            finally:
                listing.unlink(missing_ok=True)
            media_info(out)
            out.replace(target)
    return dict(path=str(target),url='/media/story/'+key)
