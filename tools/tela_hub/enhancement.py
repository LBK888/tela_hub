"""Durable, revision-bound suggestions. No changes to a render until explicitly accepted."""
from __future__ import annotations
import json
import time
from .story_skills import choices
from .transport import freeze_bundle


def attach(db, jobs):
    if not jobs:
        return
    targets = {job['id']:job for job in jobs}
    rows = db.execute("""SELECT e.*, w.status, w.batch, w.remote FROM enhancements e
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
            route=row['route'], revision=row['revision'], stale=row['revision'] != job['revision'],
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


def schedule(hub, key, route='auto', ids=None, machine=None, brief=''):
    from .core import identifier, encode, END
    group = hub.batch(key)
    jobs = selected(group, ids)
    if route not in [r['id'] for r in choices(group['kind'])]:
        raise ValueError('Unsupported story route for this task')
    if not isinstance(brief,str) or len(brief)>12000:
        raise ValueError('Story brief must be text up to 12000 characters')
    m = hub.machine(machine or group['machine'])
    for field in ('health','checked','paused'):
        m.pop(field,None)
    m['bundle'] = freeze_bundle(hub.data)
    batch_id, now = identifier(), time.time()
    with hub.db(True) as db:
        pos = db.execute('SELECT COALESCE(MAX(position),0)+1 FROM batches').fetchone()[0]
        db.execute('INSERT INTO batches VALUES(?,?,?,?,?,?,?,0)',
                   (batch_id, 'Prompt Enhance · '+group['name'], m['id'], 'enhance_prompt','queued', pos,now))
        # Reuse one loaded model for a bounded number of independent pairs.
        for index in range(0,len(jobs),8):
            worker = identifier()
            config = dict(kind='enhance_prompt', machine=m, images=[], asset_map={}, items=[],
                          target_batch=key, route=route, brief=brief.strip())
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
                config['asset_map'].update({k:v for k,v in assets.items() if v['category']!='ref_mods'})
                options = c.get('options',{})
                item = dict(id=j['id'], kind=c['kind'], prompt=c.get('prompt',''), size=c.get('final_size'),
                    frames=c.get('frames'), chunk=c.get('chunk_seconds'), audio=options.get('audio','generate'),
                    has_audio=c.get('has_audio'), output=c.get('output_ext','mp4'),
                    shared=[r['id'] for r in c.get('refs',[])],
                    assets=list(assets), refmods=[v['name'] for v in assets.values() if v['category']=='ref_mods'],
                    controls={k:options[k] for k in ('first_frame_id','last_frame_id','canvas_id','mask_id',
                        'auto_mask','mask_prompt','shots') if k in options})
                config['items'].append(item)
                db.execute('INSERT OR REPLACE INTO enhancements VALUES(?,?,?,?,0)',
                           (j['id'],worker,j['revision'],route))
            db.execute('INSERT INTO jobs(id,batch,position,status,config,created,updated) VALUES(?,?,?,?,?,?,?)',
                       (worker,batch_id,index//8,'queued',encode(config),now,now))
    return hub.batch(batch_id)


def apply(hub, key, ids=None, workers=None):
    from .core import encode, batch
    from .native_job import validate_shots
    jobs = selected(hub.batch(key), ids)
    bundle = freeze_bundle(hub.data)
    with hub.db(True) as db:
        for job in jobs:
            e = job.get('enhancement',{})
            if workers is not None and (not isinstance(workers,dict) or workers.get(job['id'])!=e.get('worker')):
                raise ValueError('Suggestion changed; review the latest version')
            result = e.get('result',{})
            if e.get('stale') or not result.get('prompts') or e['status'] not in ('succeeded','failed','cancelled'):
                raise ValueError('Suggestion missing or stale; select only ready items')
            prompts = result['prompts']
            c = job['config']
            if not isinstance(prompts,list) or not all(isinstance(p,str) and p.strip() for p in prompts):
                raise ValueError('Invalid proposal')
            if c['kind']=='storyboard':
                shots = c['options']['shots']
                for shot,prompt in zip(shots['shots'] if isinstance(shots,dict) else shots, prompts, strict=True):
                    shot['prompt']=prompt
                validate_shots(shots,set(c['asset_map']))
            else:
                c['prompt'], = prompts
                if c['kind'] in ('motion','swap','lip'):
                    batch.validate_prompt(c['prompt'],'Prompt Enhance',c['kind'],c['has_audio'])
            c['machine']['bundle']=bundle
            if not db.execute("""UPDATE jobs SET config=?,revision=revision+1,updated=?
                    WHERE id=? AND revision=? AND status='draft' AND dispatched=0 AND skipped=0""",
                    (encode(c),time.time(),job['id'],job['revision'])).rowcount or not db.execute(
                    'UPDATE enhancements SET applied=1 WHERE target=? AND worker=? AND applied=0',
                    (job['id'],e['worker'])).rowcount:
                raise ValueError('Draft changed; reload before applying')
    return hub.batch(key)
