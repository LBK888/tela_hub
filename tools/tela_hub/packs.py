"""One revisioned library row per pack. Members share immutable Hub blobs."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time
import zipfile

from . import core
from .agent import blob_name

CATEGORIES = ('ref_char', 'ref_objects')
DOCUMENTS = {'.txt', '.md', '.json', '.pdf', '.csv', '.docx'}
VOICE_TASKS = ('reference_video', 'talking_video', 'multi_reference', 'native_long_video')


def migrate(db):
    """Keep real media addresses for older viewers even when two packs share a cover."""
    if 'pack_key' in {r['name'] for r in db.execute('PRAGMA table_info(assets)')}:
        return
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    if 'pack_key' in {r['name'] for r in db.execute('PRAGMA table_info(assets)')}:
        return
    db.execute("""CREATE TABLE assets_with_packs (
        id TEXT PRIMARY KEY, category TEXT NOT NULL, name TEXT NOT NULL, blob TEXT NOT NULL,
        original TEXT, info TEXT NOT NULL, description TEXT DEFAULT '', scene TEXT DEFAULT '',
        revision INTEGER DEFAULT 1, created REAL NOT NULL, deleted INTEGER NOT NULL DEFAULT 0,
        task_only INTEGER NOT NULL DEFAULT 0, pack_key TEXT NOT NULL DEFAULT '',
        UNIQUE(category,blob,pack_key))""")
    db.execute("""INSERT INTO assets_with_packs
        SELECT id,category,name,CASE WHEN blob LIKE 'pack:%' THEN json_extract(info,'$.pack.cover') ELSE blob END,
               original,info,description,scene,revision,created,deleted,task_only,
               CASE WHEN blob LIKE 'pack:%' THEN blob ELSE '' END FROM assets""")
    db.execute('DROP TABLE assets')
    db.execute('ALTER TABLE assets_with_packs RENAME TO assets')
    db.execute("CREATE UNIQUE INDEX pack_identity ON assets(category,pack_key) WHERE pack_key<>''")


def checked_name(value):
    if (not isinstance(value, str) or not value.strip() or len(value)>180
            or value.endswith(('.', ' ')) or any(c in '<>:"/\\|?*' or ord(c)<32 for c in value)
            or value.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'{p}{i}' for p in ('COM','LPT') for i in range(1,10))}):
        raise ValueError('Invalid pack or member name')
    return value


def prepare(h, paths, category, name, description=None, scene='', *, probe=None):
    if category not in CATEGORIES or not isinstance(paths, (tuple,list)) or not paths:
        raise ValueError('Select files for one character or object pack')
    if not isinstance(scene,str) or description is not None and not isinstance(description,str):
        raise ValueError('Invalid pack description')
    checked_name(name)
    members, seen, metadata = [], set(), {}
    profile = ''
    for value in paths:
        path = Path(value)
        filename = checked_name(path.name)
        if not path.is_file() or filename.casefold() in seen or filename.casefold()=='tela-pack.json':
            raise ValueError('Expected distinct pack filenames: '+filename)
        seen.add(filename.casefold())
        stem, ext = path.stem.casefold(), path.suffix.lower()
        if ext in core.batch.IMAGES:
            role = {'headshot':'headshot','大頭照':'headshot','大頭貼':'headshot',
                    'turnaround':'turnaround','七視圖':'turnaround','7視圖':'turnaround'}.get(stem,'image')
        elif ext in core.batch.AUDIOS:
            role = 'voice'
        elif ext in DOCUMENTS:
            role = 'document'
        else:
            raise ValueError('Unsupported pack file: '+filename)
        target = h.store_blob(path, ext)
        if role!='document':
            info = (probe or core.media_info)(target)
            stream = 'audio' if role=='voice' else 'video'
            if not any(s['codec_type']==stream for s in info['streams']):
                raise ValueError('Invalid pack media: '+filename)
            metadata[target.name] = info
        elif filename.casefold()=='profile.txt' and target.stat().st_size<=65536:
            profile = target.read_text(encoding='utf-8-sig',errors='replace').strip()
        members.append(dict(role=role,name=filename,blob=target.name,bytes=target.stat().st_size))
    cover = next((m for role in ('turnaround','image','headshot') for m in members if m['role']==role),None)
    if not cover:
        raise ValueError('Include at least one image in a reference pack')
    info = dict(metadata[cover['blob']],pack=dict(cover=cover['blob'],members=members))
    return dict(name=name,category=category,info=info,description=profile if description is None else description,scene=scene)


def publish(db, record, *, duplicate=False):
    # A separate key allows copies and different voices with the same cover.
    manifest = core.encode(record['info']['pack']).encode()
    key = core.identifier()
    address = 'pack:'+(key if duplicate else hashlib.sha256(manifest).hexdigest())
    old = db.execute('SELECT id,deleted FROM assets WHERE category=? AND pack_key=?',
                     (record['category'],address)).fetchone()
    if old:
        if old['deleted']:
            db.execute('UPDATE assets SET deleted=0,revision=revision+1 WHERE id=?',(old['id'],))
        return old['id']
    db.execute('''INSERT INTO assets(id,category,name,blob,original,info,description,scene,created,pack_key)
                  VALUES(?,?,?,?,?,?,?,?,?,?)''',
               (key,record['category'],record['name'],record['info']['pack']['cover'],'managed pack',
                core.encode(record['info']),record['description'],record['scene'],time.time(),address))
    return key


def create(h, paths, category, name, description=None, scene=''):
    record = prepare(h,paths,category,name,description,scene)
    with h.db(True) as db:
        key = publish(db,record)
    return h.asset(key)


def copy_pack(h, key, revision, name):
    item = h.asset_read(key)
    if 'pack' not in item['info'] or item['revision']!=revision:
        raise ValueError('Select a current pack revision')
    with h.db(True) as db:
        if not db.execute('SELECT 1 FROM assets WHERE id=? AND revision=? AND deleted=0',(key,revision)).fetchone():
            raise ValueError('Pack changed before copy')
        copy_id = publish(db,dict(item,name=checked_name(name)),duplicate=True)
    return h.asset(copy_id)


def member(asset, role):
    return next((m for m in asset['info'].get('pack',{}).get('members',[]) if m['role']==role),None)


def reference(asset, m):
    index=asset['info']['pack']['members'].index(m)
    return dict(asset,blob=m['blob'],name=asset['name']+'_'+m['name'],
                member_path=f"/media/member/{asset['id']}/{index}")


def voice_reference(asset):
    voice=member(asset,'voice')
    if voice:
        return dict(reference(asset,voice),id=asset['id']+'~voice',category='ref_voice',
                    info={'streams':[{'codec_type':'audio'}]})


def archive(data, item, output):
    """Stream a portable, flat ZIP. Check every member before publishing it."""
    with zipfile.ZipFile(output,'w',allowZip64=True) as archive_file:
        for m in item['info']['pack']['members']:
            path = data/'blobs'/blob_name(m['blob'])
            digest = hashlib.sha256()
            with path.open('rb') as src, archive_file.open(checked_name(m['name']),'w',force_zip64=True) as dest:
                while chunk:=src.read(1<<20):
                    digest.update(chunk)
                    dest.write(chunk)
            if digest.hexdigest()!=path.stem:
                raise ValueError('Pack member checksum mismatch: '+m['name'])
        manifest = {k:item[k] for k in ('category','name','description','scene')}
        manifest.update(item['info']['pack'])
        archive_file.writestr('tela-pack.json',json.dumps(manifest,ensure_ascii=False,indent=2))


def unpack_upload(stream, folder):
    """The browser sends one JSON line then the concatenated file bodies."""
    header = stream.readline(1<<20)
    if not header.endswith(b'\n'):
        raise ValueError('Invalid pack header')
    files = json.loads(header)
    if not isinstance(files,list):
        raise ValueError('Invalid pack contents')
    paths = []
    for f in files:
        path = folder/checked_name(f['name'])
        remaining = f['size']
        if type(remaining)!=int or remaining<0 or path.exists():
            raise ValueError('Invalid or duplicate pack file')
        with path.open('xb') as out:
            while remaining:
                chunk = stream.read(min(1<<20,remaining))
                if not chunk:
                    raise ValueError('Incomplete pack upload')
                out.write(chunk)
                remaining -= len(chunk)
        paths.append(path)
    if stream.read(1):
        raise ValueError('Unexpected pack data')
    return paths


def bind(kind, images, voices, options, request):
    """Called after batch expansion so each picture keeps its own voice."""
    if not isinstance(request.get('pack_voice',True),bool):
        raise ValueError('pack_voice must be a boolean')
    result = []
    auto = (kind in VOICE_TASKS and not voices and request.get('pack_voice',True)
            and options.get('audio','generate')=='generate')
    for image in images:
        if 'pack' in image['info']:
            voice = voice_reference(image) if auto else None
            if voice:voices.append(voice)
            head = member(image,'headshot')
            if kind in ('facefix','facefix_pro','talking_video') and head:
                image = reference(image,head)
        result.append(image)
    return result
