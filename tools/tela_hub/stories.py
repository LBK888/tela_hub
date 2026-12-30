"""Lossless H3 text blocks, revisioned edits and non-binding asset variants."""
from pathlib import Path
import json
import re
import time
import hashlib
from .core import encode, identifier

def parse(text, source):
    text=text.lstrip('\ufeff').strip()
    if source.lower().endswith('.json'):
        items=json.loads(text)
        if not isinstance(items,list):raise ValueError('Story JSON must be an array')
        return items
    result=[]
    for i,part in enumerate(re.split(r'(?m)^---[ \t]*\r?$',text)):
        if not part.strip():continue
        m=re.fullmatch(r'(?ims)positive:[ \t]*(.*?)^negative:[ \t]*(.*?)^name:[ \t]*(.*?)\s*',part.strip())
        if not m:raise ValueError(f'{source} #{i+1}: expected positive / negative / name')
        positive,negative,name=[v.strip() for v in m.groups()]
        duration=re.search(r'(?:^|_)(\d{1,3})s(?:_|\.)',source,re.I)
        result.append(dict(name=name,positive=positive,negative=negative,source=source,seconds=int(duration[1]) if duration else 15))
    return result


def fields(x):
    name=x['name'].strip()
    positive=x['positive'].strip()
    negative=x.get('negative','').strip()
    source=x.get('source','manual')
    seconds=float(x.get('seconds',15))
    if not name or not positive or not 0.2<=seconds<=600 or len(name)>512 or '\n' in name:
        raise ValueError('A name, prompt and valid duration are required')
    assets=x.get('assets',[])
    if not isinstance(assets,list) or not all(isinstance(a,str) for a in assets):raise ValueError('Invalid asset links')
    values=(name,positive,negative,source,x.get('parent'),encode(assets),seconds)
    fingerprint=hashlib.sha256(encode(values).encode()).hexdigest()
    return (*values,fingerprint)


def insert(db,x):
    key=identifier()
    values=fields(x)
    db.execute("""INSERT INTO stories(name,positive,negative,source,parent,assets,seconds,fingerprint,id,created)
        VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(fingerprint) DO NOTHING""",(*values,key,time.time()))
    return db.execute('SELECT id FROM stories WHERE fingerprint=?',(values[-1],)).fetchone()[0]


def ingest(h,a):
    entries=[]
    if a.get('folder'):
        folder=Path(a['folder'])
        if not folder.is_absolute() or not folder.is_dir():raise ValueError('Use an absolute story directory')
        for path in sorted(folder.glob('*.txt')):
            if path.is_symlink():continue
            text=path.read_text('utf-8-sig')
            if text.lstrip().lower().startswith('positive:'):
                entries.extend(parse(text,path.name))
    else:entries=parse(a['text'],a.get('filename','upload.txt'))
    if not entries:raise ValueError('No story blocks found')
    with h.db(True) as db:
        before=db.total_changes
        mapping={}
        # Parents first when reimporting a JSON archive on another Hub.
        for x in sorted(entries,key=lambda x:bool(x.get('parent'))):
            item=dict(x,parent=mapping.get(x.get('parent'),x.get('parent')))
            key=insert(db,item)
            if x.get('id'):mapping[x['id']]=key
        return dict(read=len(entries),added=db.total_changes-before,mapping=mapping)


def search(h,a):
    offset=max(0,int(a.get('offset',0)))
    limit=min(200,max(1,int(a.get('limit',50))))
    where=['archived=0']
    args=[]
    if a.get('search'):
        where.append('(name LIKE ? OR positive LIKE ? OR source LIKE ?)')
        args+=['%'+a['search']+'%']*3
    if a.get('asset'):
        where.append('EXISTS (SELECT 1 FROM json_each(stories.assets) WHERE value=?)')
        args.append(a['asset'])
    if a.get('source'):
        where.append('source=?')
        args.append(a['source'])
    clause=' FROM stories WHERE '+' AND '.join(where)
    with h.db() as db:
        total=db.execute('SELECT count(*)'+clause,args).fetchone()[0]
        rows=db.execute('SELECT id,name,source,parent,seconds,revision,assets,substr(positive,max(1,instr(positive,"[Shot 1] ")),120) preview'+clause+
                        ' ORDER BY source,rowid LIMIT ? OFFSET ?',(*args,limit,offset))
        return dict(total=total,items=[dict(r,assets=json.loads(r['assets'])) for r in rows],
                    sources=[r[0] for r in db.execute('SELECT DISTINCT source FROM stories WHERE archived=0 ORDER BY source')])


def fetch(h,ids):
    if not isinstance(ids,list) or not ids:raise ValueError('Choose at least one story')
    with h.db() as db:
        items=[]
        for key in ids:
            row=db.execute('SELECT * FROM stories WHERE id=? AND archived=0',(key,)).fetchone()
            if not row:raise ValueError('Story unavailable')
            items.append(dict(row,assets=json.loads(row['assets'])))
        return items


def save(h,a):
    with h.db(True) as db:
        if a.get('id'):
            if a.get('archive'):
                cur=db.execute('UPDATE stories SET archived=1,revision=revision+1 WHERE id=? AND revision=?',(a['id'],a['revision']))
            else:
                cur=db.execute("""UPDATE stories SET name=?,positive=?,negative=?,source=?,parent=?,assets=?,
                    seconds=?,fingerprint=?,revision=revision+1 WHERE id=? AND revision=? AND archived=0""",
                    (*fields(a),a['id'],a['revision']))
            if not cur.rowcount:raise ValueError('Story changed. Reload before editing')
            return dict(id=a['id'])
        return dict(id=insert(db,a))


def delete(h,revisions):
    if not isinstance(revisions,dict) or not revisions:
        raise ValueError('Select stories to delete')
    with h.db(True) as db:
        for key,revision in revisions.items():
            if not db.execute('DELETE FROM stories WHERE id=? AND revision=? AND archived=0',
                              (key,revision)).rowcount:
                raise ValueError('Story changed. Refresh before deleting')
    return dict(deleted=len(revisions))


def export(h,a):
    if a.get('all') is True:
        with h.db() as db:
            rows=[dict(r,assets=json.loads(r['assets'])) for r in db.execute('SELECT * FROM stories WHERE archived=0 ORDER BY rowid')]
    else:rows=fetch(h,a['ids'])
    if a.get('format')=='json':return encode(rows)
    return ''.join('positive: \n'+x['positive']+'\n\nnegative: '+x['negative']+'\nname: '+x['name']+'\n---\n' for x in rows)


def remember(db,config,key):
    ref=config.get('story_ref')
    if not ref:return
    if config.get('story_windows'):
        from .continuity import parts
        for window,prompt in zip(config['story_windows'],parts(config['prompt']),strict=True):
            remember(db,dict(story_ref=window,prompt=prompt,asset_map=config['asset_map']),key)
        return
    return insert(db,dict(parent=ref['id'],name=ref['name'][:490]+' · '+key[:6],source='Hub VLM',
                    positive=config['prompt'],negative=ref.get('negative',''),seconds=ref['seconds'],
                    assets=list(config['asset_map'])))
