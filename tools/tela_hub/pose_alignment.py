"""Queued pose preparation; only replace a still-unchanged Motion draft."""
from __future__ import annotations

import json
import math
from pathlib import Path
import tempfile
import time

import quiet_process as subprocess

from .artifacts import result_path, verified
from .core import encode

PROMPT = '''Use the person in <Picture 1> as the identity and appearance reference.
Create one still image of that same person, preserving their face, hairstyle,
body proportions, clothing, accessories and rendering style from <Picture 1>.
Use <Picture 2> ONLY as the body pose and camera reference. Match the visible
performer body orientation, head angle, gaze, arm and hand positions, leg and foot
positions, weight distribution and silhouette exactly. Match its camera azimuth,
elevation, viewing angle, shot scale and framing. Preserve the environment and
visual style of <Picture 1>, adapting perspective and lighting naturally.
Do not copy the identity, face, clothes or background from <Picture 2>.
One person, one coherent image; no collage, text or extra limbs.'''


def extract_start_frame(source, output):
    """Prefer the 10th decoded frame; skip black/white fades within 60 frames."""
    probe=subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(source),
        '-an','-vf','scale=64:64','-vsync','0','-frames:v','60','-pix_fmt','gray',
        '-f','rawvideo','pipe:1'],capture_output=True,timeout=60)
    if probe.returncode:raise ValueError('Cannot decode guide video: '+probe.stderr.decode(errors='replace')[-500:])
    length=64*64
    frames=[probe.stdout[i:i+length] for i in range(0,len(probe.stdout)-length+1,length)]
    if not frames:raise ValueError('Guide video contains no decodable frames')
    preferred=min(9,len(frames)-1)
    order=list(range(preferred,len(frames)))+list(range(preferred-1,-1,-1))
    chosen=None
    for index in order:
        values=frames[index]
        mean=sum(values)/length
        deviation=math.sqrt(sum((v-mean)**2 for v in values)/length)
        extremes=sum(v<=12 or v>=243 for v in values)/length
        if deviation>4.5 and extremes<.985:
            chosen=index
            break
    if chosen is None:raise ValueError('The opening 60 frames are blank or nearly uniform. Trim the guide video before pose alignment.')
    process=subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-i',str(source),
        '-vf',f'select=eq(n\\,{chosen})','-frames:v','1',str(output)],capture_output=True,timeout=60)
    if process.returncode or not Path(output).is_file():
        raise ValueError('Cannot extract starting pose: '+process.stderr.decode(errors='replace')[-500:])
    return chosen+1


def assert_editable(db, key, revision):
    row=db.execute('''SELECT j.*,b.deleted,b.status batch_status FROM jobs j
        JOIN batches b ON j.batch=b.id WHERE j.id=?''',(key,)).fetchone()
    if not row or row['status']!='draft' or row['batch_status']!='draft' or row['deleted'] or row['dispatched'] or row['skipped'] or row['revision']!=revision:
        raise ValueError('Reload an unchanged Motion Control draft before aligning its pose')
    if json.loads(row['config'])['kind']!='motion':raise ValueError('Pose alignment is available for Motion Control drafts only')
    previous=db.execute('''SELECT p.applied,j.status FROM pose_alignments p
        JOIN jobs j ON j.id=p.worker WHERE p.target=?''',(key,)).fetchone()
    if previous and not previous['applied'] and previous['status'] not in ('failed','cancelled'):
        raise ValueError('Pose alignment is already queued for this draft')
    return row


def schedule(h,args):
    job=h.job(args['id'])
    return schedule_batch(h,dict(id=job['batch'],revisions={job['id']:args['revision']},
                                 **{k:args[k] for k in ('method','hint','enhance','auto_enqueue','machine','route','brief') if k in args}))


def schedule_batch(h,args):
    from . import native_job, studio
    from .transport import freeze_bundle
    from .story_skills import choices
    method=args.get('method','ideogram')
    kind={'outline':'ideogram_edit','ideogram':'ideogram_edit','h3':'image_edit','controlnet':'controlnet'}.get(method)
    if not kind:raise ValueError('Unknown pose method')
    hint=args.get('hint','')
    if not isinstance(hint,str) or len(hint)>1000:raise ValueError('Invalid pose instruction')
    key=args['id']
    revisions=args['revisions']
    options=dict(method=method,enhance=args.get('enhance',False),auto_enqueue=args.get('auto_enqueue',False),
                 machine=args.get('machine'),route=args.get('route','auto'),brief=args.get('brief',''))
    if any(type(options[k])!=bool for k in ('enhance','auto_enqueue')):raise ValueError('Expected boolean flags')
    if options['route'] not in [c['id'] for c in choices('motion')] or not isinstance(options['brief'],str) or len(options['brief'])>12000:
        raise ValueError('Invalid enhancement route or brief')

    def check(db):
        parent,rows=studio.editable(db,key,revisions)
        if parent['kind']!='motion':raise ValueError('Select Motion Control drafts')
        if options['auto_enqueue'] and db.execute('SELECT 1 FROM story_runs WHERE batch=?',(key,)).fetchone():
            raise ValueError('Keep ordered stories together')
        for row in rows:
            assert_editable(db,row['id'],row['revision'])
            if pending(db,[row['id']]) or db.execute("""SELECT 1 FROM enhancements e JOIN jobs w ON e.worker=w.id
                WHERE e.target=? AND w.status NOT IN ('succeeded','failed','cancelled')""",(row['id'],)).fetchone():
                raise ValueError('Wait for the previous alignment or enhancement')
        return parent,rows

    with h.db() as db:parent,rows=check(db)
    if options['enhance']:h.vlm_machine(options['machine'] or parent['machine'])
    machine=h.machine(parent['machine'])
    for k in ('health','checked','paused'):machine.pop(k,None)
    from .model_store import locate
    if method in ('controlnet','ideogram') and machine.get('transport')=='local' and machine.get('comfy_root') and not locate(
            machine,'vitpose-l-wholebody.onnx',['detection']):
        raise ValueError('ViTPose is missing. Choose Ideogram outline instead.')
    machine['bundle']=freeze_bundle(h.data)
    configs=[]
    frames={}
    indices=[]
    for row in rows:
        original=json.loads(row['config'])
        source=h.data/'blobs'/original['source']['blob']
        if source not in frames:
            with tempfile.TemporaryDirectory(prefix='pose-',dir=h.data) as tmp:
                frame=Path(tmp)/'guide.png'
                index=extract_start_frame(source,frame)
                raw=h.asset_import(frame,'ref_pics',f'pose-frame-{index}.png',task_only=True)
                reference=raw
                if method=='outline':
                    outline=Path(tmp)/'outline.png'
                    subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(frame),'-vf',
                        'edgedetect=low=0.07:high=0.18,dilation','-frames:v','1',str(outline)],
                        check=True,capture_output=True,timeout=60)
                    reference=h.asset_import(outline,'ref_pics',f'pose-outline-{index}.png',task_only=True)
                frames[source]=(index,raw,reference)
        index,raw,reference=frames[source]
        indices.append(index)
        aspect=original.get('aspect_ratio')
        if not aspect or aspect=='original':aspect=original['final_size'].replace('x',':')
        person=(original.get('original_images') or original['images'])[0]
        request=dict(kind=kind,machine=machine['id'],images=[person['id']],aspect_ratio=aspect,
                     megapixels=2 if method=='h3' else 1.1)
        if kind=='controlnet':
            request.update(sources=[reference['id']],frames=5,options=dict(audio='none',control_strength=1.4),
                           prompt='One still shot of the person in <Picture 1>. Keep the exact same face, clothes, hairstyle and background. The person is posed exactly as the supplied skeleton with matching limb placement and camera angle. No camera motion.')
        else:
            prompt={'h3':PROMPT,'outline':"Show the person from the first image, in the original setting and clothes, in a completely different pose. Use the second image as a monochrome outline pose map only. Precisely match its shoulder, elbow, wrist, hip, knee and ankle positions. Preserve identity, face, hair, outfit and background from the first image. Full photographic realism. No visible lines, colored joints, diagram, second person or text.",'ideogram':"Show the person from the first image, in the original setting and clothes, in a completely different pose. Use the second image as a stick-figure pose map only. Precisely match its shoulder, elbow, wrist, hip, knee and ankle positions. Preserve identity, face, hair, outfit and background from the first image. Full photographic realism. No visible lines, colored joints, diagram, second person or text."}[method]
            request.update(secondary_images=[reference['id']],image_count=1,prompt=prompt)
        if hint.strip():request['prompt']=hint.strip()+' '+request['prompt']
        item,=native_job.expand_requests(request)
        config,=h.native_configs(item,machine)
        config['pose_guide_id']=raw['id']
        if method in ('controlnet','ideogram'):config['pose_map_id']=reference['id']
        configs.append(config)
    options['expected']={r['id']:r['revision']+1 for r in rows}
    with h.db(True) as db:
        check(db)
        group=dict(name='起始姿勢一致 · '+parent['name'],machine=parent['machine'],kind=kind)
        run=studio.insert_batch(db,group,configs,'queued',method)
        workers=list(db.execute('SELECT id FROM jobs WHERE batch=? ORDER BY position',(run,)))
        for row,worker,index in zip(rows,workers,indices,strict=True):
            db.execute('INSERT OR REPLACE INTO pose_alignments(target,worker,revision,applied,frame,note) VALUES(?,?,?,0,?,NULL)',
                       (row['id'],worker['id'],row['revision'],index))
        db.execute('INSERT INTO pose_runs(id,parent,phase,data) VALUES(?,?,?,?)',
                   (run,key,'aligning' if options['enhance'] or options['auto_enqueue'] else 'manual',encode(options)))
    return h.batch(run)


def pending(db,ids):
    return any(db.execute("""SELECT 1 FROM pose_alignments p JOIN jobs w ON w.id=p.worker
        LEFT JOIN pose_runs r ON r.id=w.batch WHERE p.target=? AND
        ((p.applied=0 AND w.status NOT IN ('failed','cancelled')) OR r.phase IN ('aligning','enhancing'))""",
        (key,)).fetchone() for key in ids)


def choose_image(h,args):
    """Switch the draft's active snapshot without changing generation settings."""
    from .studio import editable
    key=args['id']
    choice=args.get('choice')
    if choice not in ('original','aligned'):raise ValueError('Choose original or aligned')
    with h.db(True) as db:
        found=db.execute('SELECT batch FROM jobs WHERE id=?',(key,)).fetchone()
        if not found:raise ValueError('Unknown draft')
        parent,rows=editable(db,found[0],{key:args['revision']})
        config=json.loads(rows[0]['config'])
        if parent['kind']!='motion' or config['kind']!='motion' or not config.get('original_images'):
            raise ValueError('Choose an aligned Motion Control draft')
        if choice=='original':
            if not config.get('pose_alignment'):raise ValueError('Already using original')
            config['aligned_images']=config['images']
            config['last_pose_alignment']=config.pop('pose_alignment')
            config['images']=config['original_images']
        else:
            if config.get('pose_alignment') or not config.get('aligned_images') or not config.get('last_pose_alignment'):
                raise ValueError('No previous alignment available')
            config['images']=config.pop('aligned_images')
            config['pose_alignment']=config.pop('last_pose_alignment')
        if not (h.data/'blobs'/config['images'][0]['blob']).is_file():
            raise ValueError('Selected image is no longer available')
        db.execute('UPDATE jobs SET config=?,revision=revision+1,updated=? WHERE id=?',
                   (encode(config),time.time(),key))
        db.execute("""UPDATE pose_runs SET phase='stopped',error='Draft image changed'
            WHERE phase IN ('aligning','enhancing') AND id IN
            (SELECT w.batch FROM pose_alignments p JOIN jobs w ON w.id=p.worker WHERE p.target=?)""",(key,))
    return h.job(key)


def attach(db,jobs,data=None):
    for job in jobs:
        row=db.execute("""SELECT p.*,w.status,w.batch,r.phase,r.error,r.result,json_extract(r.data,'$.method') method,
            COALESCE(json_extract(w.config,'$.pose_guide_id'),json_extract(w.config,'$.pose_map_id'),
                     json_extract(w.config,'$.images[1].id'),json_extract(w.config,'$.source.id')) guide_id,
            json_extract(w.config,'$.pose_map_id') map_id
            FROM pose_alignments p JOIN jobs w ON w.id=p.worker LEFT JOIN pose_runs r ON r.id=w.batch
            WHERE target=?""",(job['id'],)).fetchone()
        if not row:continue
        info=job['pose_alignment']=dict(row)
        if data and row['status']=='failed' and row['map_id']:
            try:
                with (data/'logs'/(row['worker']+'.log')).open('rb') as log:
                    log.seek(max(0,log.seek(0,2)-16384))
                    info['skeleton_failed']=b'No reliable single-person skeleton' in log.read()
            except OSError:pass


def check_run(db,run,phase):
    from .studio import editable
    record=db.execute('SELECT * FROM pose_runs WHERE id=? AND phase=?',(run,phase)).fetchone()
    if not record:raise ValueError('Pose workflow already advanced')
    opts=json.loads(record['data'])
    revisions={k:v+int(phase=='enhancing') for k,v in opts['expected'].items()}
    parent,rows=editable(db,record['parent'],revisions)
    for row in rows:
        if not db.execute("""SELECT 1 FROM pose_alignments p JOIN jobs w ON w.id=p.worker
            WHERE p.target=? AND p.applied=1 AND w.batch=? AND w.status='succeeded'""",(row['id'],run)).fetchone():
            raise ValueError('Pose result missing or not applied')
        if phase=='enhancing' and not db.execute("""SELECT 1 FROM enhancements e JOIN jobs w ON w.id=e.worker
            WHERE e.target=? AND e.applied=1 AND e.revision=? AND w.batch=? AND w.status='succeeded'""",
            (row['id'],row['revision']-1,record['enhancement'])).fetchone():
            raise ValueError('Enhancement incomplete or stale')
    return parent,rows


def advance(h,record):
    from . import enhancement,studio
    phase=record['phase']
    run=record['id']
    opts=json.loads(record['data'])
    with h.db() as db:
        worker_batch=run if phase=='aligning' else record['enhancement']
        batch=db.execute('SELECT status,deleted FROM batches WHERE id=?',(worker_batch,)).fetchone()
        if not batch or batch['deleted'] or batch['status'] in ('cancelled','failed','cancelling'):
            raise ValueError('Helper batch failed or cancelled')
        if batch['status']!='succeeded':return
        if phase=='aligning' and db.execute("""SELECT 1 FROM pose_alignments p JOIN jobs w ON w.id=p.worker
                WHERE w.batch=? AND p.applied=0""",(run,)).fetchone():return
    if phase=='aligning' and opts['enhance']:
        enhancement.schedule(h,record['parent'],ids=list(opts['expected']),machine=opts['machine'],
                             route=opts['route'],brief=opts['brief'],pose_run=run)
        return
    with h.db(True) as db:
        parent,rows=check_run(db,run,phase)
        result=None
        if opts['auto_enqueue']:result=studio.enqueue_rows(db,parent,rows)
        db.execute("UPDATE pose_runs SET phase='done',result=? WHERE id=?",(result,run))


def apply_results(h):
    with h.db() as db:
        rows=[dict(r) for r in db.execute('''SELECT p.* FROM pose_alignments p
            JOIN jobs w ON w.id=p.worker WHERE p.applied=0 AND w.status='succeeded' ''')]
    for row in rows:
        worker=h.job(row['worker']);remote=worker.get('remote') or {}
        name='output.'+worker['config'].get('output_ext','png')
        path=result_path(h.data,worker['id'],name)
        metadata=remote.get('files',{}).get(name)
        if not metadata or not verified(path,metadata):
            with h.db(True) as db:db.execute("UPDATE pose_alignments SET applied=-1,note='Missing or invalid output' WHERE worker=?",(worker['id'],))
            continue
        target=h.job(row['target'])
        # Import before the transaction so media probing cannot hold the DB lock.
        try:
            with tempfile.TemporaryDirectory(prefix='pose-output-',dir=h.data) as tmp:
                if name=='output.mp4':
                    frame=Path(tmp)/'aligned.png'
                    subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(path),'-frames:v','1',str(frame)],
                                   capture_output=True,check=True,timeout=60)
                    path=frame
                asset=h.asset_import(path,'ref_pics','aligned-'+row['target'][:8]+'.png',task_only=True)
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            with h.db(True) as db:db.execute('UPDATE pose_alignments SET applied=-1,note=? WHERE worker=?',(str(exc),worker['id']))
            continue
        with h.db(True) as db:
            current=db.execute('SELECT * FROM jobs WHERE id=?',(row['target'],)).fetchone()
            link=db.execute('SELECT * FROM pose_alignments WHERE target=?',(row['target'],)).fetchone()
            parent=db.execute('SELECT status,deleted FROM batches WHERE id=?',(target['batch'],)).fetchone()
            if not link or link['worker']!=row['worker'] or link['applied']:continue
            if current['batch']!=target['batch'] or current['revision']!=row['revision'] or current['status']!='draft' or current['dispatched'] or current['skipped'] or parent['deleted'] or parent['status']!='draft':
                db.execute("UPDATE pose_alignments SET applied=-1,note='Draft changed; aligned image was not applied' WHERE target=?",(row['target'],))
                continue
            config=json.loads(current['config'])
            config.setdefault('original_images',config['images'])
            config['images']=[h.snapshot(asset)]
            config.pop('aligned_images',None)
            config.pop('last_pose_alignment',None)
            config['pose_alignment']=dict(worker=worker['id'],frame=row['frame'],guide_id=worker['config'].get('pose_guide_id'))
            db.execute('UPDATE jobs SET config=?,revision=revision+1,updated=? WHERE id=?',
                       (encode(config),time.time(),row['target']))
            db.execute("UPDATE pose_alignments SET applied=1,note='Aligned image applied' WHERE target=?",(row['target'],))


def step(h):
    apply_results(h)
    with h.db() as db:
        records=list(db.execute("SELECT * FROM pose_runs WHERE phase IN ('aligning','enhancing')"))
    for record in records:
        try:advance(h,record)
        except (ValueError,KeyError,OSError) as exc:
            with h.db(True) as db:
                db.execute("UPDATE pose_runs SET phase='stopped',error=? WHERE id=? AND phase=?",
                           (str(exc),record['id'],record['phase']))
