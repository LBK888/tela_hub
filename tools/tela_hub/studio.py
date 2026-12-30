"""Batch operations, result metadata and discovery shared by the UI and CLI."""
import json
from fractions import Fraction
import secrets
import time
from .core import encode, identifier, set_vram, batch
from .artifacts import result_path, verified
from .agent import linked
from .recycle import recycle
from .transport import freeze_bundle

SCHEMA = """
CREATE TABLE IF NOT EXISTS dismissed_issues(job TEXT PRIMARY KEY, occurrence TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pose_runs(
 id TEXT PRIMARY KEY, parent TEXT NOT NULL, phase TEXT NOT NULL, data TEXT NOT NULL,
 enhancement TEXT, result TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS pose_alignments(
 target TEXT PRIMARY KEY, worker TEXT NOT NULL, revision INTEGER, applied INTEGER DEFAULT 0,
 frame INTEGER, note TEXT);
CREATE TABLE IF NOT EXISTS media_notes(
 scope TEXT, item TEXT, data TEXT NOT NULL, PRIMARY KEY(scope,item));
CREATE TABLE IF NOT EXISTS stories(
 id TEXT PRIMARY KEY, name TEXT NOT NULL, positive TEXT NOT NULL, negative TEXT NOT NULL,
 source TEXT NOT NULL, fingerprint TEXT UNIQUE, parent TEXT, assets TEXT NOT NULL,
 revision INTEGER DEFAULT 1, created REAL NOT NULL, seconds REAL NOT NULL, archived INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS story_family ON stories(parent);
CREATE TABLE IF NOT EXISTS story_runs(
 id TEXT PRIMARY KEY, batch TEXT UNIQUE, phase TEXT, data TEXT, updated REAL);
"""

def editable(db, key, revisions):
    parent=db.execute("SELECT * FROM batches WHERE id=? AND deleted=0 AND status='draft'",(key,)).fetchone()
    if not parent or not isinstance(revisions,dict) or not revisions:
        raise ValueError('Select jobs from one draft')
    rows=[r for r in db.execute("SELECT * FROM jobs WHERE batch=? ORDER BY position",(key,)) if r['id'] in revisions]
    if len(rows)!=len(revisions) or any(r['status']!='draft' or r['dispatched'] or r['skipped']
                                      or r['revision']!=revisions[r['id']] for r in rows):
        raise ValueError('Selection changed. Reload this draft')
    return parent,rows


def new_seed(old):
    return (int(old)+1+secrets.randbelow(2**32-1))%2**32


def change(config, data):
    if 'seed' not in config or config['kind'].endswith('_prompt'):
        raise ValueError('Only generation drafts support these changes')
    if 'vram_gb' in data:
        if config.get('comfy'):raise ValueError('ComfyUI manages VRAM')
        set_vram(config,data['vram_gb'])
    shots=config.get('options',{}).get('shots')
    targets=(shots['shots'] if isinstance(shots,dict) else shots) or [config]
    if 'seed' in data:
        n=data['seed']
        if n is not None and (type(n)!=int or not 0<=n<2**32):
            raise ValueError('Invalid seed')
        config['seed']=new_seed(config['seed']) if n is None else n
        if shots:
            for i,shot in enumerate(targets):
                shot['seed']=new_seed(shot.get('seed',0)) if n is None else (n+i)%2**32
    if 'prompt' in data:
        mode=data.get('mode','set')
        for target in targets:
            old=target.get('prompt','')
            p=data['prompt']
            if mode=='append':p=old.rstrip()+'\n'+p
            elif mode=='replace' and data.get('find'):p=old.replace(data['find'],p)
            elif mode!='set':raise ValueError('Provide text to replace')
            if not isinstance(p,str) or not p.strip():raise ValueError('Empty prompt')
            if config.get('adapter')!='native':
                batch.validate_prompt(p,'Batch edit',config['kind'],config['has_audio'])
            if config['kind']=='native_long_video' and not config.get('comfy'):
                from .continuity import compile_prompt
                p=compile_prompt(p,config['frames'],config['options'],len(config.get('story_windows',[])))
            target['prompt']=p


def insert_batch(db, parent, configs, status, label):
    key=identifier()
    now=time.time()
    db.execute("""INSERT INTO batches(id,name,machine,kind,status,position,created)
                  VALUES(?,?,?,?,?,(SELECT COALESCE(MAX(position),0)+1 FROM batches),?)""",
               (key,parent['name']+' · '+label,parent['machine'],parent['kind'],status,now))
    for i,c in enumerate(configs):
        # Only migrate new copies. Leave previously dispatched jobs and retries frozen.
        if c.get('options',{}).get('latent_upscaler') and not c.get('latent_target_size') and c.get('megapixels'):
            from .latent import plan_upscale
            cap=int(Fraction(str(c['megapixels']))*1_000_000)
            aspect=c['aspect_ratio']
            if aspect=='original':
                ref=c.get('source') or c['images'][0]
                row=db.execute('SELECT info FROM assets WHERE id=?',(ref['id'],)).fetchone()
                ratio=batch.display_ratio(json.loads(row['info']))
            else:
                ratio=Fraction(aspect.replace(':','/'))
            geo=batch.geometry(ratio,cap)
            c['size']='x'.join(map(str,geo['native']))
            c['final_size']='x'.join(map(str,geo['final']))
            plan_upscale(c,cap)
        db.execute('INSERT INTO jobs(id,batch,position,status,config,created,updated) VALUES(?,?,?,?,?,?,?)',
                   (identifier(),key,i,status,encode(c),now,now))
    return key


def enqueue_rows(db,parent,rows):
    key=parent['id']
    if db.execute('SELECT 1 FROM story_runs WHERE batch=?',(key,)).fetchone():
        raise ValueError('Keep ordered stories together')
    for row in rows:
        if db.execute("""SELECT 1 FROM enhancements e JOIN jobs j ON j.id=e.worker
            WHERE target=? AND j.status NOT IN ('failed','cancelled','succeeded')""",(row['id'],)).fetchone():
            raise ValueError('Wait for selected enhancements')
    if len(rows)==db.execute("SELECT count(*) FROM jobs WHERE batch=? AND status='draft'",(key,)).fetchone()[0]:
        db.execute("UPDATE batches SET status='queued' WHERE id=?",(key,))
    else:
        key=insert_batch(db,parent,[],'queued','選取項目')
    db.executemany("UPDATE jobs SET status='queued',batch=?,position=?,updated=? WHERE id=?",
                   [(key,i,time.time(),r['id']) for i,r in enumerate(rows)])
    return key


def bulk(h,a):
    key=a['id']
    action=a.get('action','edit')
    bundle=freeze_bundle(h.data)
    with h.db(True) as db:
        parent,rows=editable(db,key,a['revisions'])
        if action=='enqueue':
            from .pose_alignment import pending
            if pending(db,[r['id'] for r in rows]):raise ValueError('Wait for starting-pose alignment before enqueueing')
            key=enqueue_rows(db,parent,rows)
        elif action in ('edit','copy'):
            configs=[]
            for row in rows:
                c=json.loads(row['config'])
                change(c,a)
                c['machine']['bundle']=bundle
                if action=='copy':
                    configs.append(c)
                else:
                    db.execute("UPDATE jobs SET config=?,revision=revision+1,updated=? WHERE id=?",
                               (encode(c),time.time(),row['id']))
            if configs:key=insert_batch(db,parent,configs,'draft','副本')
        else:raise ValueError('Unknown batch action')
    return h.batch(key)


def regenerate(h,a):
    with h.db(True) as db:
        row=db.execute('SELECT * FROM jobs WHERE id=?',(a['id'],)).fetchone()
        if not row or row['status']!='succeeded':raise ValueError('Select a completed render')
        parent=db.execute('SELECT * FROM batches WHERE id=?',(row['batch'],)).fetchone()
        c=json.loads(row['config'])
        if c.get('output_ext','mp4') not in ('mp4','png','wav') or 'seed' not in c:
            raise ValueError('Choose a seeded render')
        for asset in [*c.get('images',[]),*c.get('asset_map',{}).values(),c.get('source')]:
            if asset and not (h.data/'blobs'/asset['blob']).is_file():
                raise ValueError('Original input unavailable: '+asset['name'])
        change(c,{} if a.get('same_seed') else {'seed':None})
        c['machine']['bundle']=freeze_bundle(h.data)
        if c['kind'] in ('image','image_edit','motion','swap','lip') or c.get('adapter')=='native':
            current=json.loads(db.execute('SELECT config FROM machines WHERE id=?',(parent['machine'],)).fetchone()[0])
            for field in ('tela','engine_version','release','engine_home'):
                if field in current:c['machine'][field]=current[field]
        if c['kind'] in ('image','image_edit','character_designer'):
            from .native_job import merged_options
            c['options']=merged_options(c['kind'],c['machine'],c['options'])
        c['from_job']=row['id']
        key=insert_batch(db,parent,[c],'queued' if a.get('enqueue') is True else 'draft','重新生成')
    return h.batch(key)


def notes(h,a):
    scope=a['scope']
    table={'asset':'assets','result':'jobs'}[scope]
    ids=a['ids']
    if not isinstance(ids,list) or not ids:raise ValueError('Select media')
    with h.db(True) as db:
        for key in ids:
            if not db.execute('SELECT 1 FROM '+table+' WHERE id=?',(key,)).fetchone():raise ValueError('Unknown item')
            row=db.execute('SELECT data FROM media_notes WHERE scope=? AND item=?',(scope,key)).fetchone()
            item=json.loads(row[0]) if row else {}
            for field in ('favorite','rating','tags','collection'):
                if field in a:item[field]=a[field]
            if item.get('rating',0) not in range(6) or len(encode(item))>2500:raise ValueError('Invalid metadata')
            db.execute('INSERT OR REPLACE INTO media_notes VALUES(?,?,?)',(scope,key,encode(item)))
    return {'updated':len(ids)}


def gallery(h,a):
    with h.db() as db:
        rows=db.execute("""SELECT j.id,j.batch,j.updated,j.status,b.name,b.kind,b.machine,m.data,
           json_extract(j.config,'$.seed') seed,json_extract(j.config,'$.final_size') size,
           coalesce(json_extract(j.config,'$.output_ext'),'mp4') ext,
           coalesce(json_extract(j.config,'$.comfy.name'),json_extract(j.config,'$.options.checkpoint'),
              json_extract(j.config,'$.machine.preset'),'') model
           FROM jobs j JOIN batches b ON j.batch=b.id LEFT JOIN media_notes m ON m.scope='result' AND m.item=j.id
           WHERE j.status IN ('succeeded','failed','cancelled') AND json_extract(j.remote,'$.files') IS NOT NULL
           ORDER BY j.updated DESC""")
        result=[]
        for r in rows:
            if r['ext'] not in ('png','mp4','wav'):continue
            if not result_path(h.data,r['id'],'output.'+r['ext']).is_file():continue
            item=dict(r)
            item['notes']=json.loads(item.pop('data') or '{}')
            result.append(item)
        return result


def recycle_gallery(h,ids):
    if not isinstance(ids,list) or not ids or not all(isinstance(i,str) for i in ids):
        raise ValueError('Choose results')
    done,errors=[],[]
    with h.lifecycle_lock:
        for key in dict.fromkeys(ids):
            try:
                with h.db(True) as db:
                    row=db.execute("""SELECT status,config,remote FROM jobs WHERE id=?
                        AND status IN ('succeeded','failed','cancelled') AND NOT EXISTS
                        (SELECT 1 FROM cleanups WHERE batch=jobs.batch AND status='pending')""",(key,)).fetchone()
                    if not row or linked(h.data/'results'):
                        raise ValueError('Result unavailable or cleanup in progress')
                    remote=json.loads(row['remote'] or '{}')
                    ext=json.loads(row['config']).get('output_ext') or 'mp4'
                    name='output.'+ext
                    meta=remote.get('files',{}).get(name)
                    if ext not in ('mp4','png','wav') or not meta:
                        raise ValueError('No archived media')
                    path=result_path(h.data,key,name)
                    if not verified(path,meta):
                        raise ValueError('File missing or changed since rendering')
                    remote.setdefault('recycled',{})[name]=meta
                    db.execute('UPDATE jobs SET remote=? WHERE id=?',(encode(remote),key))
                    recycle(path)
                done.append(key)
            except (OSError,ValueError,KeyError) as exc:
                errors.append(dict(id=key,error=str(exc)))
    return dict(recycled=done,errors=errors)


def dismiss(h,a):
    with h.db(True) as db:
        if a.get('undo'):
            db.execute('DELETE FROM dismissed_issues WHERE job=? AND occurrence=?',(a['id'],a['occurrence']))
        else:
            row=db.execute('SELECT id,updated FROM jobs WHERE id=?',(a['id'],)).fetchone()
            if not row or (a['occurrence']!=str(row['updated']) and not db.execute(
                    'SELECT 1 FROM enhancements WHERE target=? AND worker=?',(a['id'],a['occurrence'])).fetchone()):
                raise ValueError('Issue changed. Refresh the queue')
            db.execute('INSERT OR REPLACE INTO dismissed_issues VALUES(?,?)',(a['id'],a['occurrence']))
    return dict(id=a['id'])


def overview(h):
    issues=[]
    with h.db() as db:
        for r in db.execute("""SELECT j.id,j.batch,j.position,j.updated,j.error,j.status,b.name,b.kind,b.machine,
              json_extract(j.remote,'$.files."output.mp4"') main,
              json_extract(j.remote,'$.files."comparison.mp4"') comparison,
              json_extract(j.config,'$.source.id') source
              FROM jobs j JOIN batches b ON b.id=j.batch WHERE b.deleted=0 AND j.status IN ('failed','orphaned')
              AND b.kind!='enhance_prompt' ORDER BY j.updated DESC"""):
            issues.append(dict(r,occurrence=str(r['updated']),repair=bool(r['main'] and result_path(h.data,r['id'],'output.mp4').is_file() and not r['comparison'] and r['source'] and r['kind']!='lip')))
        for r in db.execute("""SELECT t.id,t.batch,t.position,b.machine,b.name,w.remote,w.error,w.id worker
            FROM enhancements e JOIN jobs t ON t.id=e.target JOIN jobs w ON w.id=e.worker JOIN batches b ON b.id=t.batch
            WHERE b.deleted=0 AND b.status='draft' AND t.skipped=0 AND w.status IN ('failed','succeeded')
            AND e.applied=0 AND t.revision=e.revision"""):
            x=next((s for s in json.loads(r['remote'] or '{}').get('suggestions',[]) if s['id']==r['id']),{})
            if not x.get('prompts'):
                issues.append(dict(id=r['id'],batch=r['batch'],position=r['position'],name=r['name'],machine=r['machine'],
                                   kind='enhance_prompt',occurrence=r['worker'],error=x.get('error') or r['error']))
        excluded=dict(db.execute('SELECT job,occurrence FROM dismissed_issues'))
        history={}
        for r in db.execute("""SELECT b.machine,b.kind,avg(json_extract(j.remote,'$.elapsed_seconds')) average,
                       count(*) n FROM jobs j JOIN batches b ON j.batch=b.id WHERE j.status='succeeded'
                       AND json_extract(j.remote,'$.elapsed_seconds')>0 GROUP BY b.machine,b.kind HAVING count(*)>=2"""):
            history[r['machine']+'/'+r['kind']]=dict(r)
    hidden=[x for x in issues if excluded.get(x['id'])==x['occurrence']]
    return {'issues':[x for x in issues if excluded.get(x['id'])!=x['occurrence']],
            'dismissed_issues':hidden,'history':history}


def input_ids(c):
    """Include older segment jobs, native extras and references only once per job."""
    ids=set(c.get('asset_map') or {})
    for field in ('images','original_images','refs','sources','voices'):
        ids.update(a['id'] for a in c.get(field) or [] if isinstance(a,dict) and a.get('id'))
    if (c.get('source') or {}).get('id'):ids.add(c['source']['id'])
    return {key.removesuffix('~voice') for key in ids}


def result_links(h, key=None):
    """Index actual media inputs once per listing, independent of library size."""
    with h.db() as db:
        rows=db.execute("""SELECT j.id,j.batch,b.name,j.status,j.position,j.config,
            coalesce(json_extract(j.config,'$.output_ext'),'mp4') ext,
            json_extract(j.remote,'$.files') files
            FROM jobs j JOIN batches b ON b.id=j.batch
            WHERE b.deleted=0 AND j.status IN ('succeeded','failed','cancelled')
            AND json_extract(j.remote,'$.files') IS NOT NULL
            ORDER BY j.updated DESC""")
        for row in rows:
            ext=row['ext']
            if ext not in ('mp4','wav','png'):continue
            filename='output.'+ext
            files=json.loads(row['files'])
            if filename not in files:continue
            c=json.loads(row['config'])
            ids=input_ids(c)
            if key is not None and key not in ids:continue
            if not ids:continue
            try:
                size=result_path(h.data,row['id'],filename).stat().st_size
            except (OSError,ValueError):
                continue
            if size and size==files[filename].get('bytes',size):
                yield ids,{k:row[k] for k in ('id','batch','name','status','position','ext')}


def library(h,category):
    from collections import Counter
    items=h.assets(category)
    if not items:return []
    # Gallery links expire when media or history is removed. Frozen jobs survive both.
    counts=Counter()
    with h.db() as db:
        rows=db.execute("""SELECT j.config FROM jobs j JOIN batches b ON b.id=j.batch
            WHERE j.status='succeeded' AND j.skipped=0
            AND b.kind NOT IN ('character_prompt','motion_prompt','enhance_prompt')""")
        for row in rows:
            counts.update(input_ids(json.loads(row['config'])))
    return [dict(a,usage_count=counts.get(a['id'],0)) for a in items]


def usage(h,key):
    h.asset(key)
    return [item for _,item in result_links(h,key)]


def hide_assets(h,revisions):
    if not isinstance(revisions,dict) or not revisions:raise ValueError('Select assets')
    with h.db(True) as db:
        for key,revision in revisions.items():
            if not db.execute("""UPDATE assets SET deleted=1,revision=revision+1
                    WHERE id=? AND revision=? AND deleted=0""",(key,revision)).rowcount:
                raise ValueError('An asset changed. Reload before removing the selection')
    return dict(hidden=len(revisions))
