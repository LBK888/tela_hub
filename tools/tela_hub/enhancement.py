"""Durable, revision-bound suggestions. Apply to unchanged drafts only, never to queued or running renders."""
from __future__ import annotations
import json
import time
from .story_skills import choices
from .transport import freeze_bundle
from .stories import remember


def attach(db, jobs):
    if not jobs:
        return
    targets = {job['id']:job for job in jobs}
    rows = db.execute("""SELECT e.*, w.status, w.batch, w.remote,
        json_extract(w.config,'$.auto_apply') auto_apply, json_extract(w.config,'$.auto_enqueue') auto_enqueue FROM enhancements e
        JOIN jobs w ON w.id=e.worker JOIN jobs t ON t.id=e.target WHERE t.batch=?""",
        (jobs[0]['batch'],))
    cache = {}
    for row in rows:
        job = targets.get(row['target'])
        if not job:
            continue
        if row['worker'] not in cache:
            remote = json.loads(row['remote'] or '{}')
            cache[row['worker']] = {x['id']:x for x in remote.get('suggestions', [])}
        result = cache[row['worker']].get(job['id'], {})
        job['enhancement'] = dict(worker=row['worker'], batch=row['batch'], status=row['status'],
            route=row['route'], revision=row['revision'], stale=row['revision'] + row['applied'] != job['revision'],
            auto_apply=bool(row['auto_apply']), auto_enqueue=bool(row['auto_enqueue']),
            applied=bool(row['applied']), result=result)


def selected(group, ids):
    jobs = [j for j in group['jobs'] if j['status']=='draft' and not j['dispatched'] and not j['skipped']]
    if group['status']!='draft' or group['deleted'] or not choices(group['kind']) or not jobs:
        raise ValueError('Choose an editable generation draft with prompts')
    if ids is not None:
        if not isinstance(ids,list) or not ids or not set(ids) <= {j['id'] for j in jobs}:
            raise ValueError('Select available jobs in this draft')
        jobs = [j for j in jobs if j['id'] in ids]
    return jobs


def schedule(hub, key, route='auto', ids=None, machine=None, brief='', auto_apply=True, auto_enqueue=False, pose_run=None):
    from .core import identifier, encode, END
    if not isinstance(auto_apply,bool):
        raise ValueError('auto_apply must be a boolean')
    group = hub.batch(key)
    jobs = selected(group, ids)
    if not isinstance(auto_enqueue,bool) or auto_enqueue and (not auto_apply or len(jobs)!=len(selected(group,None))):
        raise ValueError('Automatic enqueue requires auto-apply and the entire draft')
    if route not in [r['id'] for r in choices(group['kind'])]:
        raise ValueError('Unsupported story route for this task')
    if not isinstance(brief,str) or len(brief)>12000:
        raise ValueError('Story brief must be text up to 12000 characters')
    m = hub.vlm_machine(machine or group['machine'],magic=route=='magic')
    muse_files = (m.get('health') or {}).get('muse_files')
    for field in ('health','checked','paused'):
        m.pop(field,None)
    m['bundle'] = freeze_bundle(hub.data)
    batch_id, now = identifier(), time.time()
    with hub.db(True) as db:
        from .pose_alignment import pending,check_run
        if pose_run:
            parent,targets=check_run(db,pose_run,'aligning')
            if parent['id']!=key or {r['id'] for r in targets}!={j['id'] for j in jobs}:raise ValueError('Pose targets changed')
            db.execute("UPDATE pose_runs SET phase='enhancing',enhancement=? WHERE id=?",(batch_id,pose_run))
        elif pending(db,[j['id'] for j in jobs]):
            raise ValueError('Wait for starting pose before enhancing')
        pos = db.execute('SELECT COALESCE(MAX(position),0)+1 FROM batches').fetchone()[0]
        db.execute('INSERT INTO batches(id,name,machine,kind,status,position,created,deleted) VALUES(?,?,?,?,?,?,?,0)',
                   (batch_id, 'Prompt Enhance · '+group['name'], m['id'], 'enhance_prompt','queued', pos,now))
        # Reuse one loaded model for a bounded number of independent pairs.
        for index in range(0,len(jobs),8):
            worker = identifier()
            config = dict(kind='enhance_prompt', machine=m, images=[], asset_map={}, items=[],
                          target_batch=key, auto_apply=auto_apply, auto_enqueue=auto_enqueue, route=route, brief=brief.strip())
            config['muse_files']=muse_files
            for j in jobs[index:index+8]:
                row = db.execute("""SELECT j.status,j.revision,w.status active FROM jobs j
                    LEFT JOIN enhancements e ON e.target=j.id LEFT JOIN jobs w ON w.id=e.worker
                    WHERE j.id=?""",(j['id'],)).fetchone()
                if row['active'] and row['active'] not in END:
                    raise ValueError('Prompt enhancement already scheduled for this item')
                if row['status']!='draft' or row['revision']!=j['revision']:
                    raise ValueError('Draft changed; reload before enhancing')
                c = j['config']
                assets = dict(c.get('asset_map',{}))
                if not assets:
                    for a in c['images']:
                        assets[a['id']] = dict(a, category='ref_pics')
                    if c.get('source'):
                        a=c['source']
                        assets[a['id']] = dict(a, category='ref_voice' if c['kind']=='lip' else 'ref_vids')
                # Only vision/audio inputs and the creative brief cross to the VLM host.
                # Never forward render credentials, checkpoint paths or baked weights.
                config['asset_map'].update({k:v for k,v in assets.items() if v['category'] not in ('ref_mods','ref_latents')})
                options = c.get('options',{})
                item = dict(id=j['id'], kind=c['kind'], prompt=c.get('prompt',''), size=c.get('final_size'),
                    frames=c.get('frames'), chunk=c.get('chunk_seconds'), audio=options.get('audio','generate'),
                    has_audio=c.get('has_audio'), output=c.get('output_ext','mp4'),
                    shared=[r['id'] for r in c.get('refs',[])],
                    assets=[k for k,v in assets.items() if v['category']!='ref_latents'], refmods=[v['name'] for v in assets.values() if v['category']=='ref_mods'],
                    controls={k:options[k] for k in ('first_frame_id','last_frame_id','canvas_id','mask_id',
                        'auto_mask','mask_prompt','shots','anchor_frames','anchor_audio','soft_anchor','snapback','control_strength','control_start','control_end') if k in options})
                if c.get('story_ref'):
                    item['story_ref']=c['story_ref']
                if c['kind']=='character_designer':
                    item['sheet_prefix']=sheet_prefix(c)
                    item['prompt']=c.get('sheet_note','')
                if c['kind']=='motion':
                    item['controls']['pose_priority']=c.get('pose_priority',True)
                    item['motion_performer']=c.get('performer') or 'the main performer in <Video 1>'
                if c['kind']=='native_long_video' and not c.get('comfy'):
                    from .continuity import parts,window_lengths
                    beats=parts(c['prompt'])
                    lengths=window_lengths(c['frames'],options)
                    if len(beats)==1 and len(lengths)>1:
                        # A single story is planning input only. Never send it to every window.
                        item['plan_frames']=lengths
                    elif len(beats)>1:
                        if len(lengths)!=len(beats):
                            raise ValueError('Match one prompt to each native window before enhancing')
                        if '<d>' in brief:
                            raise ValueError('Put dialogue inside its own window prompt, not the shared brief')
                        item['windows']=[dict(prompt=p,frames=n) for p,n in zip(beats,lengths,strict=True)]
                        for window,story in zip(item['windows'],c.get('story_windows',[])):
                            window['name']=story['name']
                config['items'].append(item)
                db.execute('INSERT OR REPLACE INTO enhancements VALUES(?,?,?,?,0)',
                           (j['id'],worker,j['revision'],route))
            db.execute('INSERT INTO jobs(id,batch,position,status,config,created,updated) VALUES(?,?,?,?,?,?,?)',
                       (worker,batch_id,index//8,'queued',encode(config),now,now))
    return hub.batch(batch_id)


def apply(hub, key, ids=None, workers=None):
    jobs = selected(hub.batch(key), ids)
    bundle = freeze_bundle(hub.data)
    with hub.db(True) as db:
        for job in jobs:
            e = job.get('enhancement',{})
            if workers is not None and (not isinstance(workers,dict) or workers.get(job['id'])!=e.get('worker')):
                raise ValueError('Suggestion changed; review the latest version')
            result = e.get('result',{})
            if e.get('stale') or e.get('applied') or result.get('error') or not result.get('prompts') or e['status'] not in ('succeeded','failed','cancelled'):
                raise ValueError('Suggestion missing or stale; select only ready items')
            config = proposal_config(job['config'], result['prompts'], bundle)
            if not db.execute("""UPDATE jobs SET config=?,revision=revision+1,updated=?
                    WHERE id=? AND revision=? AND status='draft' AND dispatched=0 AND skipped=0""",
                    (config,time.time(),job['id'],job['revision'])).rowcount or not db.execute(
                    'UPDATE enhancements SET applied=1 WHERE target=? AND worker=? AND applied=0',
                    (job['id'],e['worker'])).rowcount:
                raise ValueError('Draft changed; reload before applying')
            remember(db,json.loads(config),job['id'])
    return hub.batch(key)


def sheet_prefix(c):
    """Preserve the compiled reference numbering, layout and any draft edits."""
    note=c.get('sheet_note','').strip()
    return c['prompt'].removesuffix('\n'+note) if note else c['prompt']


def proposal_config(c, prompts, bundle):
    from .core import encode, batch
    from .native_job import validate_shots
    if not isinstance(prompts,list) or not all(isinstance(p,str) and p.strip() for p in prompts):
        raise ValueError('Invalid proposal')
    if c['kind']=='storyboard':
        shots = c['options']['shots']
        for shot,prompt in zip(shots['shots'] if isinstance(shots,dict) else shots, prompts, strict=True):
            shot['prompt']=prompt
        validate_shots(shots,set(c['asset_map']))
    else:
        prompt, = prompts
        if c['kind']=='character_designer':
            prefix=sheet_prefix(c)+'\n'
            if not prompt.startswith(prefix) or not prompt[len(prefix):].strip():
                raise ValueError('Character sheet layout must be preserved')
            c['sheet_note']=prompt[len(prefix):]
        if c['kind']=='native_long_video' and not c.get('comfy'):
            from .continuity import compile_prompt,window_lengths
            expected=len(window_lengths(c['frames'],c['options']))
            prompt=compile_prompt(prompt,c['frames'],c['options'],expected)
        c['prompt']=prompt
        if c['kind'] in ('motion','swap','lip'):
            batch.validate_prompt(c['prompt'],'Prompt Enhance',c['kind'],c['has_audio'])
    c['machine']['bundle']=bundle
    return encode(c)


def apply_completed(db, worker, remote):
    # Run inside the transaction that records the terminal worker state.
    # Old worker snapshots without the flag keep their review-only behavior.
    cfg = json.loads(db.execute('SELECT config FROM jobs WHERE id=?',(worker,)).fetchone()[0])
    if cfg.get('kind')!='enhance_prompt' or cfg.get('auto_apply') is not True:
        return
    rows = db.execute('''SELECT t.id,t.config FROM enhancements e
        JOIN jobs t ON t.id=e.target JOIN batches b ON t.batch=b.id
        WHERE e.worker=? AND e.applied=0 AND e.revision=t.revision
        AND b.id=? AND b.status='draft' AND b.deleted=0
        AND t.status='draft' AND t.dispatched=0 AND t.skipped=0''',(worker,cfg['target_batch']))
    editable = {r['id']:r['config'] for r in rows}
    for result in remote['suggestions']:
        target = result['id']
        if target not in editable or result.get('error'):
            continue
        try:
            config = proposal_config(json.loads(editable.pop(target)), result.get('prompts'), cfg['machine']['bundle'])
        except ValueError as exc:
            # A bad suggestion must not roll back the other successful items.
            result['error'] = str(exc)
            result.pop('prompts', None)
            continue
        db.execute('UPDATE jobs SET config=?,revision=revision+1,updated=? WHERE id=?',
                   (config,time.time(),target))
        db.execute('UPDATE enhancements SET applied=1 WHERE target=? AND worker=?',(target,worker))
        remember(db,json.loads(config),target)


def enqueue_completed(db,worker):
    """Run after the last successful worker update, in the same transaction."""
    from .pose_alignment import pending
    row=db.execute("""SELECT j.batch,json_extract(j.config,'$.target_batch') target
        FROM jobs j JOIN batches b ON b.id=j.batch
        WHERE j.id=? AND b.deleted=0 AND b.status='running'
        AND json_extract(j.config,'$.auto_enqueue')=1""",(worker,)).fetchone()
    if not row:return
    workers=db.execute('SELECT status,config FROM jobs WHERE batch=?',(row['batch'],)).fetchall()
    if any(w['status']!='succeeded' for w in workers):return
    expected={item['id'] for w in workers for item in json.loads(w['config'])['items']}
    target=row['target']
    jobs=db.execute("""SELECT t.id,t.status,t.dispatched,t.revision,e.revision original,e.applied,w.batch source
        FROM jobs t LEFT JOIN enhancements e ON e.target=t.id LEFT JOIN jobs w ON w.id=e.worker
        WHERE t.batch=? AND t.skipped=0""",(target,)).fetchall()
    if not expected or expected!={j['id'] for j in jobs}:return
    if any(j['status']!='draft' or j['dispatched'] or j['source']!=row['batch'] or
           not j['applied'] or j['revision']!=j['original']+1 for j in jobs):return
    if pending(db,expected):return
    if db.execute("UPDATE batches SET status='queued' WHERE id=? AND status='draft' AND deleted=0",(target,)).rowcount:
        db.execute("UPDATE jobs SET status='queued',updated=? WHERE batch=? AND status='draft' AND skipped=0",
                   (time.time(),target))
