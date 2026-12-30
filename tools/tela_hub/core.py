"""Durable catalog, drafts and queue; shared by HTTP, CLI and dispatcher."""
from __future__ import annotations

from contextlib import contextmanager
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import quiet_process as subprocess
import sys
import threading
import time
import uuid

TOOLS = Path(__file__).resolve().parents[1]
from .paths import app_home, engine_home
REPO = app_home()
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import batch_render as batch
from .catalog import TASKS, supports_vram

KINDS = tuple(TASKS)
CATEGORIES = {'ref_char': batch.IMAGES, 'ref_objects': batch.IMAGES, 'ref_pics': batch.IMAGES,
              'ref_vids': batch.VIDEOS, 'ref_voice': batch.AUDIOS,
              'ref_masks': batch.IMAGES | batch.VIDEOS, 'ref_mods': {'.safetensors'}, 'ref_latents': {'.safetensors'}}
ACTIVE = ('starting', 'running', 'waiting', 'comparing', 'collecting', 'cancelling', 'orphaned')
END = ('succeeded', 'failed', 'cancelled')
UNSET = object()

def validate_vram(value):
    if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or value<=0):
        raise ValueError('vram_gb must be a positive finite number or null for automatic memory management')


def apply_draft_vram(config,request):
    if 'vram_gb' in request:
        set_vram(config,request['vram_gb'])
    elif supports_vram(config['kind']) and not config.get('comfy') and 'vram_budget' not in config.get('options',{}):
        set_vram(config,config['machine'].get('default_vram_gb'))


def set_vram(config, value):
    if config.get('comfy') and value is not None:raise ValueError('ComfyUI manages VRAM in its own workflow')
    if not supports_vram(config['kind']):raise ValueError('VRAM budget does not apply to this task')
    validate_vram(value)
    previous=config.get('options',{}).get('vram_budget','auto')
    config['vram_gb']=float(value) if value is not None else None
    config['vram_budget']=format(value,'.12g')+'gb' if value is not None else 'auto'
    if config.get('adapter')=='native':config['options']=dict(config['options'],vram_budget=config['vram_budget'])
    if config.get('window_planning') and previous!=config['vram_budget']:
        from .continuity import configure_windows,parts
        old=config['options']['window_frames'],config['options']['window_overlap']
        configure_windows(config,config['window_planning'])
        if len(parts(config['prompt']))>1 and old!=(config['options']['window_frames'],config['options']['window_overlap']):
            raise ValueError('The new VRAM budget changes the scripted timeline. Create a new draft and replan the prompts.')

POSE_RULE = ('Performance and starting-pose priority: pose the character from <Picture 1> in its own setting '
             'from frame one. Use the selected performer in <Video 1> only for the starting joint angles, '
             'head direction, gaze and subsequent motion timing. Adapt the pose to the pictured proportions. '
             'In any visual conflict preserve the identity, outfit, style and environment of <Picture 1>.')


def identifier():
    return uuid.uuid4().hex


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def media_info(path):
    result = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-show_format',
                             '-of', 'json', str(path)], capture_output=True, timeout=40, check=True)
    info = json.loads(result.stdout)
    # Keep the stream metadata needed by the existing geometry adapter.
    info.pop('programs', None)
    info.get('format', {}).pop('filename', None)
    return info


class Hub:
    def __init__(self, data):
        self.data = Path(data).resolve()
        self.lifecycle_lock = threading.RLock()
        self.closing = threading.Event()
        self.data.mkdir(parents=True, exist_ok=True)
        for name in ('blobs', 'logs', 'results', 'thumbs'):
            (self.data / name).mkdir(exist_ok=True)
        from .studio import SCHEMA
        with self.db() as db:
            db.executescript(SCHEMA+'''
                CREATE TABLE IF NOT EXISTS machines (
                    id TEXT PRIMARY KEY, config TEXT NOT NULL, health TEXT, checked REAL, paused INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS assets (
                    id TEXT PRIMARY KEY, category TEXT NOT NULL, name TEXT NOT NULL, blob TEXT NOT NULL,
                    original TEXT, info TEXT NOT NULL, description TEXT DEFAULT '', scene TEXT DEFAULT '',
                    revision INTEGER DEFAULT 1, created REAL NOT NULL, UNIQUE(category, blob));
                CREATE TABLE IF NOT EXISTS batches (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, machine TEXT NOT NULL, kind TEXT NOT NULL,
                    status TEXT NOT NULL, position INTEGER NOT NULL, created REAL NOT NULL, deleted INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, batch TEXT NOT NULL, position INTEGER NOT NULL, status TEXT NOT NULL,
                    config TEXT NOT NULL, revision INTEGER DEFAULT 1, remote TEXT, error TEXT,
                    created REAL NOT NULL, updated REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS job_batch ON jobs(batch, position);
                CREATE TABLE IF NOT EXISTS enhancements (
                    target TEXT PRIMARY KEY, worker TEXT NOT NULL, revision INTEGER, route TEXT, applied INTEGER);
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS cleanups (
                    batch TEXT PRIMARY KEY, status TEXT NOT NULL, error TEXT, updated REAL NOT NULL);
            ''')
            if 'dispatched' not in {r['name'] for r in db.execute('PRAGMA table_info(jobs)')}:
                db.execute('ALTER TABLE jobs ADD COLUMN dispatched INTEGER DEFAULT 0')
                db.execute('UPDATE jobs SET dispatched=1 WHERE status NOT IN ("draft","queued")')
            if 'skipped' not in {r['name'] for r in db.execute('PRAGMA table_info(jobs)')}:
                db.execute('ALTER TABLE jobs ADD COLUMN skipped INTEGER NOT NULL DEFAULT 0')
            if 'deleted' not in {r['name'] for r in db.execute('PRAGMA table_info(assets)')}:
                db.execute('ALTER TABLE assets ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0')
            if 'task_only' not in {r['name'] for r in db.execute('PRAGMA table_info(assets)')}:
                db.execute('ALTER TABLE assets ADD COLUMN task_only INTEGER NOT NULL DEFAULT 0')
            from .packs import migrate
            migrate(db)
            if 'completed_at' not in {r['name'] for r in db.execute('PRAGMA table_info(batches)')}:
                db.execute('ALTER TABLE batches ADD COLUMN completed_at REAL')
                db.execute('''UPDATE batches SET completed_at=COALESCE(
                    (SELECT MAX(updated) FROM jobs WHERE batch=batches.id),created)
                    WHERE status IN ('succeeded','failed','cancelled')''')
            if not db.execute('SELECT 1 FROM settings WHERE key="token"').fetchone():
                db.execute('INSERT INTO settings VALUES (?,?)', ('token', secrets.token_urlsafe(32)))

    @contextmanager
    def db(self, immediate=False):
        db = sqlite3.connect(self.data / 'hub.sqlite3', timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA foreign_keys=ON')
        try:
            db.execute('BEGIN IMMEDIATE' if immediate else 'BEGIN')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def token(self):
        with self.db() as db:
            return db.execute('SELECT value FROM settings WHERE key="token"').fetchone()[0]

    def bootstrap(self):
        if self.machines():
            return
        engine = engine_home()
        comfy = Path(os.environ.get('COMFYUI_ROOT', Path.home() / 'ComfyUI'))
        executable = engine / '.local/runtime/bin' / ('tela.exe' if os.name == 'nt' else 'tela')
        preset=REPO/'local_config/default.txt';preset.parent.mkdir(parents=True,exist_ok=True)
        if not preset.exists():
            preset.write_text('checkpoint=minimax_h3_ref2va_pruned_int8_convrot.safetensors\ntext-encoder=qwen3vl_32b_minimax_h3_int8_convrot.safetensors\nvideo-vae=minimax_h3_video_vae_int8_convrot.safetensors\naudio-vae=minimax_h3_audio_vae_fp32.safetensors\nsampler=euler\nsteps=8\ncfg=1\nspark=on\n',encoding='utf-8')
        self.machine_save(dict(id='local', name='本機', transport='local', root=str(REPO / 'tela-windows-works'),
                               python=sys.executable, vlm_python=sys.executable, vlm_enabled=False,
                               comfy_root=str(comfy), tela=str(executable), preset=str(preset),
                               engine_home=str(engine), env={'TELA_MODELS':str(engine / '.local/models')}))

    def machines(self):
        with self.db() as db:
            return [dict(json.loads(r['config']), health=json.loads(r['health']) if r['health'] else None,
                         checked=r['checked'], paused=bool(r['paused'])) for r in db.execute('SELECT * FROM machines ORDER BY id')]

    def machine(self, key):
        return next((m for m in self.machines() if m['id'] == key), None) or self._missing('machine')

    @staticmethod
    def _missing(what):
        raise ValueError(f'Unknown {what}')

    def vlm_machine(self,key,magic=False):
        machine=self.machine(key)
        health=machine.get('health') or {}
        if not machine.get('vlm_enabled',True) or not health.get('vlm_ready'):
            raise ValueError('Optional VLM unavailable. Enable and check Muse Glimmer in Machine settings or use a manual prompt.')
        return machine

    def set_comfy_root(self, key, path, expected=None):
        current=self.machine(key)
        if expected is not None and expected!=current.get('comfy_root',''):
            raise ValueError('Machine settings changed. Inspect again.')
        snapshot={k:v for k,v in current.items() if k not in ('health','checked','paused')}
        saved=self.machine_save(dict(snapshot,comfy_root=path),expected=snapshot)
        return dict(id=key,comfy_root=saved['comfy_root'])

    def machine_vram(self,key,value):
        # This preference has no effect on dispatched jobs or machine health.
        validate_vram(value)
        with self.db(True) as db:
            row=db.execute('SELECT config FROM machines WHERE id=?',(key,)).fetchone()
            if not row:raise ValueError('Unknown machine')
            config=json.loads(row[0])
            config['default_vram_gb']=value
            db.execute('UPDATE machines SET config=? WHERE id=?',(encode(config),key))
        return config

    def machine_save(self, config, *, expected=None):
        from .agent import safe_id
        config = dict(config)
        for name in ('health', 'checked', 'paused'):
            config.pop(name, None)
        config['id'] = safe_id(config.get('id') or identifier())
        validate_vram(config.get('default_vram_gb'))
        config.setdefault('vlm_enabled',bool(config.get('vlm_python') and config.get('comfy_root')))
        if type(config['vlm_enabled']) is not bool:
            raise ValueError('vlm_enabled must be boolean')
        if not config.get('vlm_python') and not config.get('vlm_enabled',True):
            config['vlm_python']=config.get('python')
        policy=config.get('model_policy')
        if policy is not None and not isinstance(policy,dict):
            raise ValueError('Invalid model policy')
        if policy and 'checkpoint' in policy:
            name=policy['checkpoint']
            if (not isinstance(name,str) or not name.lower().endswith('.safetensors')
                    or name.startswith('-') or any(c in name for c in '/\\:\n\r\x00')):
                raise ValueError('Choose an H3 checkpoint filename')
        comfy = config.get('comfy_root','')
        if not isinstance(comfy,str):raise ValueError('Invalid ComfyUI root')
        comfy = comfy.strip().strip('"')
        if comfy:
            from pathlib import PurePosixPath
            folder = (PurePosixPath if config.get('transport')=='ssh' else Path)(comfy)
            if not folder.is_absolute():raise ValueError('Use an absolute ComfyUI path on the selected machine')
            if folder.name.lower()=='models':folder=folder.parent
            if config.get('transport')=='local' and (folder/'ComfyUI'/'models').is_dir() and not (folder/'models').is_dir():
                folder=folder/'ComfyUI'
            comfy=str(folder)
        config['comfy_root']=comfy
        for key in ('name', 'root', 'python', 'vlm_python', 'tela', 'preset'):
            if not isinstance(config.get(key), str) or not config[key].strip():
                raise ValueError(f'Missing machine field: {key}')
        if config.get('transport') not in ('local', 'ssh'):
            raise ValueError('Machine transport must be local or ssh (Linux)')
        if config['transport'] == 'ssh':
            import re
            if not re.fullmatch(r'[a-zA-Z0-9_.@:-]+', config.get('address', '')) or config['address'].startswith('-'):
                raise ValueError('Invalid SSH address')
            config['port'] = int(config.get('port', 22))
            if not 1 <= config['port'] <= 65535:
                raise ValueError('Invalid SSH port')
        if not isinstance(config.get('env', {}), dict) or any(not isinstance(v, str) for v in config.get('env', {}).values()):
            raise ValueError('env must be a string-to-string object')
        with self.db(True) as db:
            if db.execute('SELECT 1 FROM batches WHERE machine=? AND status IN ("running","queued")', (config['id'],)).fetchone():
                raise ValueError('Pause and finish/cancel this machine queue before changing its configuration')
            if expected is not None:
                row=db.execute('SELECT config FROM machines WHERE id=?',(config['id'],)).fetchone()
                if not row or json.loads(row[0])!=expected:raise ValueError('Machine settings changed. Inspect again.')
            db.execute('INSERT INTO machines(id,config) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET config=excluded.config,health=NULL,checked=NULL',
                       (config['id'], encode(config)))
        return config

    def store_blob(self, path, suffix):
        from .agent import digest
        sha = digest(path)
        target = self.data / 'blobs' / (sha + suffix)
        if not target.exists():
            temporary = target.with_name(target.name + '.' + identifier() + '.tmp')
            try:
                shutil.copy2(path, temporary)
                if digest(temporary) != sha:
                    raise ValueError('Asset changed during import; retry after writing it')
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        return target

    def asset_import(self, path, category, name=None, original=None, *, task_only=False, description=None, scene=None):
        if any(text is not None and not isinstance(text,str) for text in (description,scene)):
            raise ValueError('Asset description and scene must be strings')
        if category not in CATEGORIES:
            raise ValueError('Unknown asset category')
        path = Path(path).resolve(strict=True)
        if path.is_dir():
            from .packs import create
            return create(self,sorted(p for p in path.iterdir() if p.is_file() and p.name!='tela-pack.json'),
                          category,name or path.name,description,scene or '')
        name = Path(name or path.name).name
        suffix = Path(name).suffix.lower()
        if suffix not in CATEGORIES[category]:
            raise ValueError(f'Unsupported file type for {category}: {suffix}')
        target = self.store_blob(path, suffix)
        blob = target.name
        if category=='ref_latents':
            from .latent import inspect_latent
            info=inspect_latent(target)
        else:
            info = media_info(target) if category != 'ref_mods' else {'streams':[], 'format':{}}
        streams = info['streams']
        required = 'audio' if category == 'ref_voice' else 'video'
        if category != 'ref_mods' and not any(s['codec_type'] == required for s in streams):
            raise ValueError('Asset does not contain the required media stream')
        if category in ('ref_char','ref_objects') and not task_only:
            from .packs import checked_name
            info=dict(info,pack=dict(cover=blob,members=[dict(role='image',name=checked_name(name),
                                                             blob=blob,bytes=target.stat().st_size)]))
        def sidecar(kind):
            side = path.with_name(path.name + '.' + kind + '.txt')
            return side.read_text(encoding='utf-8-sig').strip() if side.is_file() else ''
        key = identifier()
        with self.db(True) as db:
            old = db.execute("SELECT id,deleted,task_only FROM assets WHERE category=? AND blob=? AND pack_key=''", (category, blob)).fetchone()
            if old:
                # Reusing a library file for one job must never hide it.
                if old['deleted'] or old['task_only'] and not task_only:
                    db.execute('UPDATE assets SET deleted=0,task_only=?,name=?,info=?,revision=revision+1 WHERE id=?',
                               (int(task_only),name,encode(info),old['id']))
                key=old['id']
            else:
                db.execute('INSERT INTO assets(id,category,name,blob,original,info,description,scene,created,task_only) VALUES(?,?,?,?,?,?,?,?,?,?)',
                           (key, category, name, blob, original or str(path), encode(info),
                            description if description is not None else sidecar('description'),
                            scene if scene is not None else sidecar('scene'), time.time(),int(task_only)))
        return self.asset(key)

    def asset_rename(self, key, revision, name):
        asset=self.asset(key)
        name=str(name).strip()
        if not name or len(name)>180 or any(c in name for c in '<>:"/\\|?*') or any(ord(c)<32 for c in name):
            raise ValueError('Use a nonempty filename without path or special characters')
        suffix='' if 'pack' in asset['info'] else Path(asset['blob']).suffix
        if not name.lower().endswith(suffix):name+=suffix
        with self.db(True) as db:
            if not db.execute('UPDATE assets SET name=?,revision=revision+1 WHERE id=? AND revision=? AND deleted=0',(name,key,int(revision))).rowcount:
                raise ValueError('Asset changed; reload before renaming')
        return self.asset(key)

    def asset_delete(self,key,revision):
        # Keep the blob and snapshot metadata for queued jobs and past previews.
        # Importing the same file again restores this library entry.
        with self.db(True) as db:
            if not db.execute('UPDATE assets SET deleted=1,revision=revision+1 WHERE id=? AND revision=? AND deleted=0',(key,int(revision))).rowcount:
                raise ValueError('Asset changed or was removed; reload before deleting')
        return {'id':key,'deleted':True,'job_files_preserved':True}

    def import_refmod(self, key, name=None, snapshot=None):
        """Register a verified baked result; the library copy survives job cleanup."""
        from .artifacts import result_path,verified
        job=self.job(key)
        remote=snapshot if snapshot is not None else job.get('remote') or {}
        if job['config']['kind']!='refmod_build' or remote.get('status')!='succeeded' or (snapshot is None and job['status']!='succeeded'):
            raise ValueError('Only a successfully completed RefMod can be added')
        metadata=remote.get('files',{}).get('output.safetensors')
        path=result_path(self.data,key,'output.safetensors')
        if not metadata or not verified(path,metadata):raise ValueError('RefMod result is missing or does not match its recorded checksum')
        default=job['config'].get('options',{}).get('name') or 'RefMod_'+key[:8]
        # Validate before importing, even if this exact content already exists.
        label=str(name or default).strip()
        if not label or len(label)>180 or any(c in label for c in '<>:"/\\|?*') or any(ord(c)<32 for c in label):raise ValueError('Invalid RefMod name')
        if not label.lower().endswith('.safetensors'):label+='.safetensors'
        asset=self.asset_import(path,'ref_mods',label)
        if name is not None and asset['name']!=label:
            asset=self.asset_rename(asset['id'],asset['revision'],label)
        remote=dict(remote,refmod_asset_id=asset['id'])
        if snapshot is None:self.update_job(key,job['status'],remote,job.get('error'))
        return asset

    def import_result(self,key,name,category=None,artifact=None,*,task_only=False):
        from .artifacts import result_path,verified
        job=self.job(key);remote=job.get('remote') or {}
        artifact=artifact or 'output.'+job['config'].get('output_ext','mp4')
        config=job['config']
        # Legacy jobs could publish RefMods without a dedicated task kind.
        is_latent=config['kind']=='latent_decode' or config.get('options',{}).get('keep_latent')
        choices={'.png':('ref_pics','ref_char','ref_objects','ref_masks'),'.mp4':('ref_vids','ref_masks'),'.wav':('ref_voice',),'.safetensors':('ref_latents',) if is_latent else ('ref_mods',)}
        categories=choices.get(Path(artifact).suffix,())
        category=category or next(iter(categories),None)
        if category not in categories:raise ValueError('Invalid asset category for this output')
        metadata=remote.get('files',{}).get(artifact)
        path=result_path(self.data,key,artifact)
        if job['status'] not in END or not metadata or not verified(path,metadata):
            raise ValueError('Only a verified, collected final output can be added to the library')
        label=str(name).strip()
        if not label or len(label)>180 or any(c in label for c in '<>:"/\\|?*') or any(ord(c)<32 for c in label):raise ValueError('Invalid asset name')
        suffix=Path(artifact).suffix
        if not label.lower().endswith(suffix):label+=suffix
        asset=self.asset_import(path,category,label,task_only=task_only)
        if task_only:return asset
        if asset['name']!=label:asset=self.asset_rename(asset['id'],asset['revision'],label)
        remote=dict(remote,result_assets=dict(remote.get('result_assets',{}),**{artifact:asset['id']}))
        if category=='ref_mods':remote['refmod_asset_id']=asset['id']
        self.update_job(key,job['status'],remote,job.get('error'))
        return asset

    def import_folder(self, root):
        result = []
        from .agent import digest
        with self.db() as db:
            row=db.execute("SELECT value FROM settings WHERE key='archived_character_blobs'").fetchone()
            archived=set(json.loads(row[0])) if row else set()
        for category, extensions in CATEGORIES.items():
            folder = Path(root) / category
            if folder.is_dir():
                for path in sorted(folder.iterdir()):
                    if path.is_file() and path.suffix.lower() in extensions and not path.name.startswith('.'):
                        if category=='ref_char' and archived and digest(path)+path.suffix.lower() in archived:
                            continue
                        result.append(self.asset_import(path, category)['id'])
        return {'imported': len(result), 'ids': result}

    @staticmethod
    def asset_row(row):
        item = dict(row)
        item['info'] = json.loads(item['info'])
        item.pop('pack_key',None)
        return item

    def assets(self, category=None):
        with self.db() as db:
            notes={r[0]:json.loads(r[1]) for r in db.execute("SELECT item,data FROM media_notes WHERE scope='asset'")}
            return [dict(self.asset_row(r),notes=notes.get(r['id'],{})) for r in db.execute('SELECT * FROM assets WHERE deleted=0 AND task_only=0 AND (? IS NULL OR category=?) ORDER BY category,name', (category, category))]

    def asset_counts(self):
        with self.db() as db:
            return dict.fromkeys(CATEGORIES, 0) | {r['category']: r['n'] for r in db.execute('SELECT category,COUNT(*) n FROM assets WHERE deleted=0 AND task_only=0 GROUP BY category')}

    def asset(self, key):
        if isinstance(key,str) and key.endswith('~voice'):
            from .packs import voice_reference
            return voice_reference(self.asset(key[:-6])) or self._missing('pack voice')
        with self.db() as db:
            row = db.execute('SELECT * FROM assets WHERE id=?', (key,)).fetchone()
            return self.asset_row(row) if row else self._missing('asset')

    def asset_read(self, key):
        from .agent import blob_name
        with self.db() as db:
            row=db.execute('SELECT * FROM assets WHERE id=? AND deleted=0',(key,)).fetchone()
            if not row:raise ValueError('Unknown or removed asset')
            asset=self.asset_row(row)
            notes=db.execute("SELECT data FROM media_notes WHERE scope='asset' AND item=?",(key,)).fetchone()
        path=self.data/'blobs'/blob_name(asset['blob'])
        if not path.is_file():raise ValueError('Managed asset file is unavailable')
        if 'pack' in asset['info']:
            members=asset['info']['pack']['members']
            for m in members:
                source=self.data/'blobs'/blob_name(m['blob'])
                if not source.is_file() or source.stat().st_size!=m['bytes']:
                    raise ValueError('Missing or incomplete pack file: '+m['name'])
            return dict(asset,notes=json.loads(notes[0]) if notes else {},bytes=sum(m['bytes'] for m in members),
                        media_path='/media/pack/'+key,thumbnail_path='/media/thumb/'+key)
        return dict(asset,notes=json.loads(notes[0]) if notes else {},bytes=path.stat().st_size,
                    sha256=asset['blob'].split('.')[0],media_path='/media/asset/'+key,
                    thumbnail_path=None if asset['category'] in ('ref_mods','ref_latents','ref_voice') else '/media/thumb/'+key)

    def asset_edit(self, key, revision, description, scene):
        with self.db(True) as db:
            updated = db.execute('UPDATE assets SET description=?,scene=?,revision=revision+1 WHERE id=? AND revision=? AND deleted=0',
                                 (description, scene, key, int(revision))).rowcount
            if not updated:
                raise ValueError('Asset was modified; reload before saving')
        return self.asset(key)

    def plan(self, request):
        if 'prompts' in request:
            prompts=request['prompts']
            fields=TASKS.get(request.get('kind'),{}).get('form',{}).get('fields',[])
            if 'prompt' not in fields or 'prompt' in request:
                raise ValueError('Use prompts instead of prompt on a workflow with a prompt field')
            if not isinstance(prompts,list) or not prompts or any(not isinstance(p,str) or not p.strip() for p in prompts):
                raise ValueError('Supply a nonempty list of nonempty prompts')
        if 'prompt_seconds' in request:
            from . import continuity, native_job
            if request.get('kind')!='native_long_video' or request.get('comfy') or not request.get('prompts'):
                raise ValueError('Use prompt_seconds with native Long Video prompts')
            durations=request['prompt_seconds']
            if (not isinstance(durations,list) or len(durations)!=len(prompts)
                or any(type(d) not in (int,float) or not 0.2<=d<=600 for d in durations)):
                raise ValueError('Supply one duration (0.2 to 600 seconds) per prompt')
            if any(len(continuity.parts(p))!=1 or continuity.HEADER.search(p) for p in prompts):
                raise ValueError('Use one prompt per segment without nested window delimiters')
            options=dict(request.get('options',{}))
            if any(k in request for k in ('frames','seconds','target_segments')) or set(options)&{'window_frames','window_overlap','latent_lengths'}:
                raise ValueError('Segment durations replace total duration and manual window settings')
            chain=options.get('latent_chain',native_job.default_latent_chain(self.machine(request['machine'])))
            geometry=continuity.latent_scene_geometry if chain else continuity.scene_geometry
            frames,windows=geometry([dict(seconds=d) for d in durations])
            request=dict(request,frames=frames,prompt=continuity.SEPARATOR.join(prompts),
                         options={**options,**windows,'latent_chain':chain})
            del request['prompts'],request['prompt_seconds']
        if 'motion_tail' in request and (request.get('kind')!='motion' or type(request['motion_tail']) is not bool):
            raise ValueError('motion_tail is a boolean for Motion Control only')
        if request.get('target_segments') is not None and (request.get('kind')!='native_long_video' or request.get('comfy')):
            raise ValueError('target_segments is only for native Long Video')
        if 'image_count' in request and request.get('kind') not in ('image_edit','character_designer','ideogram','ideogram_edit'):
            raise ValueError('image_count applies only to multi-reference editing, Character Designer and Ideogram')
        if request.get('secondary_images') and request.get('kind') not in ('image_edit','ideogram_edit','character_designer'):
            raise ValueError('Select a task that accepts secondary images')
        if TASKS.get(request.get('kind'),{}).get('adapter')=='vlm':
            self.vlm_machine(request['machine'])
        if 'files' in request:
            from .external_inputs import import_files
            request=import_files(self,request)
        kind = request['kind']
        if kind not in KINDS:
            raise ValueError('Unsupported job kind')
        if TASKS[kind].get('adapter') in ('segments','vlm'):
            from .catalog import LATENT_FIELDS
            if any(set(request.get('options',{})).intersection(fields) for fields in LATENT_FIELDS.values()):
                raise ValueError('Use native Long Video, Extend, or another supported H3 task for latent options')
        if TASKS[kind].get('adapter') not in ('segments','vlm'):
            return self.plan_native(request)
        machine = self.machine(request['machine'])
        from .transport import freeze_bundle
        machine['bundle'] = freeze_bundle(self.data)
        images = [self.asset(i) for i in dict.fromkeys(request.get('images', []))]
        if any(a.get('deleted') for a in images):raise ValueError('An image was removed from the library; reimport it before creating a new task')
        from .native_job import validate_loras
        loras=validate_loras(request.get('options',{}).get('lora',[]))
        if machine.get('model_policy') and any(any(t in item.lower() for t in ('lightx2v','turbo_fusion','turbo_8step')) for item in loras):
            raise ValueError('Do not stack a turbo LoRA on the fused video model')
        spectral=request.get('options',{}).get('spectral','off')
        if spectral!='off':
            from .native_job import requirements
            if kind.endswith('_prompt') or spectral not in ('on','speed'):raise ValueError('Invalid spectral mode')
            requirements(kind,dict(spectral=spectral),machine)
        category = 'ref_char' if kind in ('swap', 'character_prompt') else 'ref_pics'
        if not images or any(a['category'] != category for a in images):
            raise ValueError(f'Select images from {category}')
        if kind.endswith('_prompt'):
            missing_only = bool(request.get('missing_only'))
            if missing_only:
                images = [a for a in images if self.missing_prompt_fields(a)]
            if not images:
                raise ValueError('These images already have all required prompts')
            snapshots = [dict(self.snapshot(a), missing_fields=self.missing_prompt_fields(a),
                              description=a['description'], scene=a['scene']) for a in images]
            configs = [dict(kind=kind, machine=machine, images=snapshots,
                            muse_files=(machine.get('health') or {}).get('muse_files'),
                            cpu=bool(request.get('cpu')), missing_only=missing_only)]
        else:
            sources = [self.asset(i) for i in dict.fromkeys(request.get('sources', []))]
            if any(a.get('deleted') for a in sources):raise ValueError('A source was removed from the library; reimport it before creating a new task')
            source_category = 'ref_voice' if kind == 'lip' else 'ref_vids'
            if not sources or any(s['category'] != source_category for s in sources):
                raise ValueError(f'Select sources from {source_category}')
            # A prior motion batch can contain a different aligned image per video.
            # Reuse the actual pairs instead of multiplying the distinct inputs.
            pairs=None
            if request.get('reuse_pairs'):
                previous=self.batch(request['reuse_pairs'])
                if previous['kind']!=kind:raise ValueError('Input pair task kind mismatch')
                by_image={a['id']:a for a in images}
                by_source={a['id']:a for a in sources}
                pairs=[(by_source[j['config']['source']['id']],by_image[j['config']['images'][0]['id']])
                       for j in previous['jobs'] if j['config']['source']['id'] in by_source
                       and j['config']['images'][0]['id'] in by_image]
                if not pairs or {a['id'] for a,b in pairs}!=set(by_source) or {b['id'] for a,b in pairs}!=set(by_image):
                    raise ValueError('Selected assets do not match the original pairs')
            if (len(pairs) if pairs else len(sources) * len(images)) > 10000:
                raise ValueError('A batch supports at most 10,000 pairs')
            chunk = float(request.get('chunk_seconds', 10))
            if 'overlap_seconds' in request and 'context_seconds' in request:
                raise ValueError('Specify overlap_seconds or context_seconds, not both')
            context = float(request['context_seconds']) if 'context_seconds' in request else float(request.get('overlap_seconds', 3)) / 2
            if not math.isfinite(chunk) or not math.isfinite(context) or not 0 < chunk <= 60 or not 0 <= context <= 5:
                raise ValueError('Invalid chunk/context length')
            size = request.get('size')
            if size and ('megapixels' in request or 'aspect_ratio' in request):
                raise ValueError('Specify size or megapixels/aspect_ratio, not both')
            if size and size != 'auto':
                batch.size(size)
            elif size == 'auto' and kind != 'swap':
                raise ValueError('Auto aspect is only supported for swap')
            megapixels = Fraction(str(request.get('megapixels', 1.2)))
            if not Fraction(1, 10) <= megapixels <= 16:
                raise ValueError('megapixels must be between 0.1 and 16')
            cap = math.floor(megapixels * 1_000_000)
            aspect = str(request.get('aspect_ratio', '9:16'))
            ratio = None if aspect == 'original' else Fraction(aspect.replace(':', '/'))
            if ratio is not None and not Fraction(1, 8) <= ratio <= 8:
                raise ValueError('Invalid aspect_ratio')
            seed = request.get('seed')
            if seed is not None and not 0 <= int(seed) < 2**32:
                raise ValueError('Seed must be 0..4294967295 or null for random')
            configs = []
            for source,image in pairs or ((src,img) for src in sources for img in images):
                has_audio = any(s['codec_type'] == 'audio' for s in source['info']['streams'])
                if size:
                    geo = batch.geometry(batch.display_ratio(source['info'])) if size == 'auto' else {'native': batch.size(size), 'final': batch.size(size)}
                else:
                    resolved_ratio = ratio or batch.display_ratio(image['info'] if kind == 'lip' else source['info'])
                    geo = batch.geometry(resolved_ratio, cap)
                detail = image['description'].strip()
                if not detail and request.get('visual_draft',True) is True:
                    detail='The primary subject in <Picture 1>, preserving their full visual identity, clothing and rendering style.'
                override = request.get('prompt') or ''
                if not detail and not override.strip():
                    raise ValueError(f'{image["name"]}: generate or enter its character description first')
                text = override if override.strip() else batch.template_prompt(
                    kind, detail, request.get('performer') or 'the main performer in <Video 1>',
                    has_audio, image['scene'] or None if kind == 'motion' else None)
                if kind == 'motion' and request.get('pose_priority', True) and POSE_RULE not in text:
                    if not override.strip():
                        text=text.replace('\ndetailed_description:', '\n'+POSE_RULE+'\ndetailed_description:',1)
                    else:
                        text = text.replace('retention_analysis:\n', 'retention_analysis:\n' + POSE_RULE + '\n', 1) if 'retention_analysis:\n' in text else text+'\n'+POSE_RULE
                batch.validate_prompt(text, 'Hub draft', kind, has_audio)
                configs.append(dict(kind=kind, machine=machine, images=[self.snapshot(image)], source=self.snapshot(source),
                                    prompt=text, seed=secrets.randbits(32) if seed is None else int(seed),
                                    size='x'.join(map(str, geo['native'])), final_size='x'.join(map(str, geo['final'])),
                                    megapixels=float(megapixels) if not size else None, aspect_ratio=aspect if not size else None,
                                    chunk_seconds=chunk, context_seconds=context, overlap_seconds=context*2,
                                    performer=request.get('performer'),pose_priority=request.get('pose_priority',True),
                                    ref_size='0.92mp', guide_size='0.28mp',
                                    has_audio=has_audio))
                if kind=='motion':
                    configs[-1]['motion_tail']=request.get('motion_tail',True)
                if loras:configs[-1]['lora']=loras
                if spectral!='off':configs[-1]['spectral']=spectral
        key = identifier()
        now = time.time()
        with self.db(True) as db:
            position = db.execute('SELECT COALESCE(MAX(position),0)+1 FROM batches').fetchone()[0]
            db.execute('INSERT INTO batches(id,name,machine,kind,status,position,created) VALUES(?,?,?,?,?,?,?)',
                       (key, request.get('name') or f'{kind} · {len(configs)}', machine['id'], kind, 'draft', position, now))
            for index, config in enumerate(configs):
                apply_draft_vram(config,request)
                config['machine'] = {k: v for k, v in config['machine'].items() if k not in ('health', 'checked', 'paused')}
                db.execute('INSERT INTO jobs(id,batch,position,status,config,created,updated) VALUES(?,?,?,?,?,?,?)',
                           (identifier(), key, index, 'draft', encode(config), now, now))
        return self.batch(key)

    def plan_native(self, request):
        from . import native_job
        from .transport import freeze_bundle
        machine=self.machine(request['machine'])
        machine={k:v for k,v in machine.items() if k not in ('checked','paused')}
        machine['bundle']=freeze_bundle(self.data)
        configs=[]
        for item in native_job.expand_requests(request):
            if request['kind']=='inpaint' and request.get('options',{}).get('canvas_ids') and item.get('voices'):
                if self.asset(item['options']['canvas_id'])['category']!='ref_vids':
                    item['voices']=[]
            configs.extend(self.native_configs(item,machine))
        return self.save_native_batch(request,configs)

    def native_configs(self, request, machine):
        from . import native_job
        from long_render import native_frames
        kind=request['kind'];definition=TASKS[kind]
        maintenance=definition.get('adapter')=='maintenance'
        options=native_job.merged_options(kind,machine,request.get('options',{}))
        if kind=='native_long_video' and request.get('comfy'):
            options.pop('latent_chain',None)
        if maintenance:
            if kind=='update_hub' and machine['transport']!='local':raise ValueError('Hub runs on the local machine')
            config=dict(kind=kind,machine=machine,images=[],adapter='maintenance',options=options,
                        hub_home=str(REPO),hub_data=str(self.data))
            return [config]
        from .packs import bind as bind_pack
        images=[self.asset(x) for x in dict.fromkeys(request.get('images',[]))]
        ids=request.get('sources',[])
        sources=[self.asset(x) for x in (ids if kind=='latent_decode' else dict.fromkeys(ids))]
        voices=[self.asset(x) for x in dict.fromkeys(request.get('voices',[]))]
        images=bind_pack(kind,images,voices,options,request)
        if definition.get('form',{}).get('canvas_role')=='source' and sources:
            if options.get('canvas_id') and options['canvas_id']!=sources[0]['id']:raise ValueError('Canvas and selected target video must match')
            options['canvas_id']=sources[0]['id']
        if any(x['category'] not in ('ref_char','ref_pics','ref_objects') for x in images):raise ValueError('Expected image references')
        if (kind not in ('controlnet','latent_decode','extend') and any(x['category']!='ref_vids' for x in sources)) or any(x['category']!='ref_voice' for x in voices):raise ValueError('Invalid reference category')
        extra_ids=[]
        initial=None
        if 'initial_latent_id' in options:
            if kind!='native_long_video' or not options.get('latent_chain'):
                raise ValueError('A saved initial latent requires Long Video latent chaining')
            initial=self.asset(options['initial_latent_id'])
            if initial['category']!='ref_latents' or initial['info']['frames']<39:
                raise ValueError('Choose a completed H3 latent with at least 39 frames')
            extra_ids.append(initial['id'])
        for field in ('first_frame_id','last_frame_id','canvas_id','mask_id'):
            if options.get(field):extra_ids.append(options[field])
        extra_ids+=options.get('refmods',[])
        if str(options.get('audio','')).startswith('asset:'):extra_ids.append(options['audio'][6:])
        def shot_ids(value):
            if isinstance(value,str) and value.startswith('asset:'):extra_ids.append(value[6:].partition(':')[0])
            elif isinstance(value,list):
                for x in value:shot_ids(x)
            elif isinstance(value,dict):
                for x in value.values():shot_ids(x)
        shot_ids(options.get('shots',[]))
        extras=[self.asset(x) for x in dict.fromkeys(extra_ids)]
        if any(a.get('deleted') for a in images+sources+voices+extras):raise ValueError('A selected asset was removed from the library; reimport it before creating a new task')
        for field in ('first_frame_id','last_frame_id'):
            if options.get(field) and self.asset(options[field])['category'] not in ('ref_char','ref_pics'):raise ValueError('Keyframes must be images')
        if options.get('mask_id') and self.asset(options['mask_id'])['category']!='ref_masks':raise ValueError('Import masks under ref_masks')
        for refmod in options.get('refmods',[]):
            if self.asset(refmod)['category']!='ref_mods':raise ValueError('RefMod must be imported as ref_mods')
        output=definition['output']
        canvas=self.asset(options['canvas_id']) if options.get('canvas_id') else None
        if canvas and canvas['category'] not in ('ref_char','ref_pics','ref_vids'):
            raise ValueError('Canvas must be an image or video')
        if kind in ('inpaint','facefix') and canvas and canvas['category'] in ('ref_pics','ref_char'):output='png'
        if kind in ('inpaint','facefix') and output=='png':
            options.pop('audio',None)
        if kind in ('facefix','facefix_pro','inpaint') and canvas and options.get('audio')=='forced' and not any(s.get('codec_type')=='audio' for s in canvas['info'].get('streams',[])):
            options['audio']='none'
        if kind=='upscale':output='mp4' if sources else 'png'
        seconds=request.get('seconds',definition.get('form',{}).get('seconds',5))
        if kind=='facefix_pro' and canvas:
            seconds=float(canvas['info'].get('format',{}).get('duration') or canvas['info']['streams'][0].get('duration',5))
        elif canvas and canvas['category']=='ref_vids' and not request.get('frames') and 'seconds' not in request:
            seconds=float(canvas['info'].get('format',{}).get('duration') or canvas['info']['streams'][0].get('duration',5))
        frames=1 if output in ('png','safetensors') else int(request.get('frames') or native_frames(math.ceil(float(seconds)*24-0.05)))
        if kind in ('dub','facefix_pro') and sources:
            if kind=='dub':
                info=sources[0]['info']
                seconds=float(info.get('format',{}).get('duration') or info['streams'][0].get('duration') or 5)
            frames=max(1,round(float(seconds)*24))
        long_video=kind=='native_long_video' and not request.get('comfy')
        if long_video and not request.get('frames') and float(seconds)<=600 and frames>14400:
            frames=5+17*((14400-5)//17)
        if kind=='extend' and sources and sources[0]['category']=='ref_latents':
            options.setdefault('anchor_side','tail')
        if not long_video:native_job.validate(kind,options,images,sources,voices,extras,frames)
        if kind=='facefix_pro' and not images and (not request.get('prompt') or request.get('prompt')==definition['prompt_template']):
            request=dict(request,prompt='Restore the masked face. Preserve the original identity, expression, gaze, head direction, lighting and lip sync.')
        if kind=='extend':
            duration=float(sources[0]['info'].get('format',{}).get('duration') or 0)
            if duration and options.get('anchor_frames',39)>math.ceil(duration*24):
                raise ValueError('Opening anchor exceeds the source duration at 24 fps')
        native_job.requirements(kind,options,machine)
        requested_mp=request.get('megapixels',definition.get('megapixels_default',1.2))
        original_pixels=kind in ('facefix','facefix_pro') and requested_mp is None
        mp=None if original_pixels else Fraction(str(requested_mp))
        if mp is not None and not Fraction(1,10)<=mp<=32:raise ValueError('MP must be 0.1..32')
        aspect=str(request.get('aspect_ratio',definition.get('aspect_ratio_default','1:1' if kind in native_job.IDEO else '9:16')))
        frame_id=options.get('first_frame_id') or options.get('last_frame_id')
        sizing_ref=initial or canvas or next(iter(sources+images),None) or next((a for a in extras if a['id']==frame_id),None)
        if aspect=='original' and not sizing_ref:raise ValueError('Original aspect ratio requires an image or video')
        ratio=batch.display_ratio(sizing_ref['info']) if aspect=='original' else Fraction(aspect.replace(':','/'))
        if original_pixels:
            stream=next(s for s in canvas['info']['streams'] if s['codec_type']=='video')
            pixels=stream['width']*stream['height']
            if aspect=='original':
                # Preserve the displayed orientation. Padding is removed after inference.
                dims=[max(2,2*round(math.sqrt(pixels*r)/2)) for r in (ratio,1/ratio)]
                geo=dict(final=dims,native=[(n+31)//32*32 for n in dims])
            else:
                geo=batch.geometry(ratio,pixels)
        else:
            geo=batch.geometry(ratio,math.floor(mp*1_000_000))
        if kind=='character_designer':
            from .designer import compile_sheet
            sheet=compile_sheet(options.get('designer',{}),len(images)-1)
            dims=[sheet['width'],sheet['height']]
            geo=dict(native=dims,final=dims)
            mp=sheet['pixel_count']/1_000_000
            aspect=':'.join(map(str,dims))
        if initial or kind=='latent_decode' or (kind=='extend' and sources[0]['category']=='ref_latents'):
            info=(initial or sources[0])['info']
            dims=list(map(int,info['size'].split('x')))
            geo=dict(native=dims,final=dims)
            aspect='original';original_pixels=True
            if kind=='latent_decode':
                if request.get('comfy'):raise ValueError('Latent Decode requires native Tela')
                frames=native_job.latent.decode_plan(sources,options)
                seconds=frames/24 if frames else None
                output=options['decode_format']
        if kind=='dub' or options.get('snapback')=='on':
            stream=next(s for s in sizing_ref['info']['streams'] if s.get('codec_type')=='video')
            dims=[int(stream['width']),int(stream['height'])]
            geo=dict(native=dims,final=dims)
        if kind in native_job.IDEO:
            w,h=geo['native']
            if min(w,h)<256 or max(w,h)>8192 or w*h>4096**2 or max(w,h)>6*min(w,h):
                raise ValueError('Ideogram requires 256–8192 px sides, <=16.78 MP and aspect <=6:1')
            budget=0
            for image in images:
                stream=next(s for s in image['info']['streams'] if s.get('codec_type')=='video')
                width,height=stream['width'],stream['height']
                scale=min(1,math.sqrt(4096**2/(width*height)))
                budget+=max(1,int(width*scale)//32)*max(1,int(height*scale)//32)
            if budget>20480:raise ValueError('Ideogram reference token budget exceeded. Reduce image dimensions or reference count.')
        prompt_images=images or [a for a in extras if a['category'] in ('ref_char','ref_pics')]
        subject=prompt_images[0]['description'] if prompt_images else ''
        if kind in ('facefix','facefix_pro') and images and 'pack' in images[0]['info']:
            subject=''
        scene=prompt_images[0]['scene'] if prompt_images else ''
        def fill_prompt(value):
            return value.replace('{{character}}',subject or 'The main subject in the supplied reference; preserve their visible identity and appearance.').replace('{{scene}}',scene or 'Preserve the reference setting, lighting and visual style.')
        text=fill_prompt(request.get('prompt','').strip())
        if kind=='character_designer':
            text=sheet['prompt']+('\n'+text if text else '')
        if not text and kind not in ('upscale','refmod_build','storyboard','latent_decode'):
            template='prompt_template_locked' if str(options.get('audio','')).startswith('asset:') or options.get('audio')=='forced' else 'prompt_template'
            text=fill_prompt(definition.get(template) or 'Animate {{character}} with natural, coherent movement. {{scene}} No invented dialogue.')
        seed=int(request['seed']) if request.get('seed') is not None else secrets.randbits(32)
        if not 0<=seed<2**32:raise ValueError('Invalid seed')
        if options.get('shots'):
            shots=options['shots'].get('shots') if isinstance(options['shots'],dict) else options['shots']
            for index,shot in enumerate(shots):
                shot['prompt']=fill_prompt(shot['prompt'])
                shot.setdefault('seed',(seed+index)%(2**32))
        asset_map={x['id']:dict(self.snapshot(x),category=x['category']) for x in images+sources+voices+extras}
        reference_sources=[] if kind in ('controlnet','dub','extend') or definition.get('form',{}).get('canvas_role')=='source' else sources
        refs=[dict(self.snapshot(x),size=None if kind in native_job.IDEO else '0.92mp' if x in images else '0.28mp' if x in sources else None) for x in images+reference_sources+voices]
        base=dict(kind=kind,adapter='native',machine=machine,images=[self.snapshot(x) for x in images],
                  refs=refs,asset_map=asset_map,options=options,prompt=text,seed=seed,frames=frames,
                  seconds=seconds if kind=='latent_decode' or not request.get('frames') else frames/24,
                  output_ext=output,size='x'.join(map(str,geo['native'])),final_size='x'.join(map(str,geo['final'])),
                  megapixels=None if original_pixels else float(mp),aspect_ratio=aspect)
        if options.get('latent_upscaler'):
            native_job.latent.plan_upscale(base,math.floor(mp*1_000_000))
        if kind=='latent_decode':
            base['refs']=[self.snapshot(x) for x in sources]
        if long_video:
            from .continuity import compile_prompt,configure_windows,memory_context
            if options.get('latent_chain'):
                options.setdefault('audio','generate')
            if (options.get('latent_chain') or options.get('prefix_noise_aug')) and options.get('window_blend')=='auto':
                options['window_blend']='pin'
            target=request.get('target_segments')
            if 'window_frames' in options or 'window_overlap' in options:
                if target is not None:
                    raise ValueError('Clear window_frames and window_overlap before setting target_segments')
                # Preserve explicit advanced settings, including pinned prompt-library scenes.
                options.setdefault('window_frames',141)
                options.setdefault('window_overlap',39)
            else:
                apply_draft_vram(base,request)
                options=base['options']
                configure_windows(base,dict(memory_context(machine,images,sources),target_segments=target))
            native_job.validate(kind,options,images,sources,voices,extras,frames)
            base['prompt']=compile_prompt(text,frames,options)
            if options.get('latent_chain'):
                lengths=native_job.latent.window_lengths(frames,options)
                if initial:
                    if lengths[0]<=39:raise ValueError('First latent segment must exceed 39 frames')
                    base['initial_has_audio']=initial['info']['audio']
        if kind=='dub' or options.get('snapback')=='on':base.update(megapixels=None,aspect_ratio='original')
        if kind=='character_designer':
            base['sheet_note']=request.get('prompt','')
            if sheet['guide_enabled']:base['sheet_guide']=sheet['guide_geometry']
        if sources and kind!='latent_decode':base['source']=self.snapshot(sources[0])
        if 'pack_voice' in request:base['pack_voice']=request['pack_voice']
        if not sources and canvas and canvas['category']=='ref_vids':base['source']=self.snapshot(canvas)
        configs=[]
        for sampler in options.get('samplers') or [options.get('sampler')]:
            config=dict(base,options=dict(options))
            if sampler:config['options']['sampler']=sampler
            if request.get('comfy'):
                if kind in native_job.IDEO or kind in ('controlnet','dub','extend','facefix_pro','character_designer'):raise ValueError('Native Tela job required')
                from .comfy_job import bind
                if request.get('options',{}).keys()-{'audio','first_frame_id','last_frame_id'}:
                    raise ValueError('ComfyUI uses workflow settings. Clear Tela advanced options first')
                bind(config,request['comfy'],seconds)
            configs.append(config)
        return configs

    def save_native_batch(self,request,configs):
        key=identifier();now=time.time()
        with self.db(True) as db:
            position=db.execute('SELECT COALESCE(MAX(position),0)+1 FROM batches').fetchone()[0]
            db.execute('INSERT INTO batches(id,name,machine,kind,status,position,created) VALUES(?,?,?,?,?,?,?)',
                       (key,request.get('name') or TASKS[request['kind']]['label'],request['machine'],request['kind'],'draft',position,now))
            for index,config in enumerate(configs):
                apply_draft_vram(config,request)
                db.execute('INSERT INTO jobs(id,batch,position,status,config,created,updated) VALUES(?,?,?,?,?,?,?)',
                           (identifier(),key,index,'draft',encode(config),now,now))
        return self.batch(key)

    def maintenance_prepare(self,kind,machine_id,options):
        from .transport import Transport
        if TASKS.get(kind,{}).get('adapter')!='maintenance':raise ValueError('Not a maintenance operation')
        machine=self.machine(machine_id)
        if kind=='update_hub' and machine['transport']!='local':raise ValueError('Hub updates run on the local machine')
        transport=Transport(machine,self.data);transport.deploy()
        preview=transport.rpc({'action':'maintenance_prepare','kind':kind,'machine':machine,
                               'options':options,'hub_home':str(REPO)})
        key=identifier()
        machine={k:v for k,v in machine.items() if k not in ('health','checked','paused')}
        value=dict(kind=kind,machine=machine,preview=preview,created=time.time())
        with self.db(True) as db:db.execute('INSERT INTO settings VALUES(?,?)',('maintenance:'+key,encode(value)))
        return dict(preview,id=key,kind=kind,machine=machine_id)

    def maintenance_enqueue(self,key):
        from .transport import freeze_bundle
        bundle=freeze_bundle(self.data)
        with self.db(True) as db:
            row=db.execute('SELECT value FROM settings WHERE key=?',('maintenance:'+key,)).fetchone()
            if not row:raise ValueError('Inspect the operation before enqueuing')
            value=json.loads(row[0])
            batch_id=value.get('batch')
            if not batch_id:
                if time.time()-value['created']>12*3600:raise ValueError('Inspection expired; inspect again')
                machine_row=db.execute('SELECT config FROM machines WHERE id=?',(value['machine']['id'],)).fetchone()
                if not machine_row or json.loads(machine_row[0])!=value['machine']:raise ValueError('Machine settings changed; inspect again')
                machine=dict(value['machine'],bundle=bundle)
                kind=value['kind'];preview=value['preview']
                if not preview.get('ok',True):raise ValueError('Inspection failed; resolve the reported issues')
                config=dict(kind=kind,machine=machine,images=[],adapter='maintenance',
                            options=preview['options'],hub_home=str(REPO),hub_data=str(self.data))
                batch_id=identifier();now=time.time()
                position=db.execute('SELECT COALESCE(MAX(position),0)+1 FROM batches').fetchone()[0]
                db.execute('INSERT INTO batches(id,name,machine,kind,status,position,created,deleted) VALUES(?,?,?,?,?,?,?,0)',
                           (batch_id,TASKS[kind]['label'],machine['id'],kind,'queued',position,now))
                db.execute('INSERT INTO jobs(id,batch,position,status,config,created,updated) VALUES(?,?,?,?,?,?,?)',
                           (identifier(),batch_id,0,'queued',encode(config),now,now))
                value['batch']=batch_id
                db.execute('UPDATE settings SET value=? WHERE key=?',(encode(value),'maintenance:'+key))
        return self.batch(batch_id)

    @staticmethod
    def snapshot(asset):
        item={k: asset[k] for k in ('id', 'name', 'blob', 'revision')}
        if 'pack' in asset.get('info',{}) and not item['name'].lower().endswith(Path(item['blob']).suffix):
            item['name']+=Path(item['blob']).suffix
        if 'member_path' in asset:item['member_path']=asset['member_path']
        return item

    @staticmethod
    def missing_prompt_fields(asset):
        fields = ['description'] + (['scene'] if asset['category'] == 'ref_pics' else [])
        return [field for field in fields if not asset.get(field, '').strip()]

    def plan_missing_prompts(self, request):
        # One VLM load for each input category. Prompt jobs remain drafts so the
        # user can inspect the affected images before enqueuing them.
        batches = []
        for category, kind in (('ref_char', 'character_prompt'), ('ref_pics', 'motion_prompt')):
            images = [a['id'] for a in self.assets(category) if self.missing_prompt_fields(a)]
            if images:
                batches.append(self.plan(dict(request, kind=kind, images=images, missing_only=True,
                                               name=f'補上缺少提示詞 · {category} · {len(images)} 張')))
        return {'batches': batches, 'images': sum(len(j['config']['images']) for b in batches for j in b['jobs'])}

    def job_row(self,row):
        item = dict(row)
        item['config'] = json.loads(item['config'])
        if item['config'].get('kind')=='native_long_video':
            from .continuity import window_plan
            item['window_plan']=window_plan(item['config'])
        item['remote'] = json.loads(item['remote']) if item['remote'] else None
        if (item['remote'] or {}).get('recycled'):
            from .artifacts import result_path
            item['recycled']=[key for key in item['remote']['recycled']
                              if not result_path(self.data,item['id'],key).is_file()]
        remote=item['remote'] or {};elapsed=remote.get('elapsed_seconds');estimated=False
        if item.get('skipped') and not item['dispatched']:elapsed=0
        if elapsed is None and item['status'] in END:
            stamp=str(remote.get('child_pid_stamp',''))
            if stamp.isdigit() and int(stamp)>10**16:
                elapsed=max(0,float(remote.get('updated',item['updated']))-(int(stamp)/10_000_000-11644473600))
            else:
                elapsed=max(0,float(remote.get('updated',item['updated']))-item['created']);estimated=True
        item['elapsed_seconds']=round(float(elapsed),2) if elapsed is not None else None
        item['elapsed_estimated']=estimated or remote.get('elapsed_estimated',False)
        return item

    def job(self, key):
        with self.db() as db:
            row = db.execute('SELECT * FROM jobs WHERE id=?', (key,)).fetchone()
            return self.job_row(row) if row else self._missing('job')

    def batches(self):
        with self.db() as db:
            return [dict(r, cleanup=dict(c) if (c := db.execute('SELECT status,error FROM cleanups WHERE batch=?',(r['id'],)).fetchone()) else None,
                         counts={s['status']: s['n'] for s in db.execute('SELECT status,COUNT(*) n FROM jobs WHERE batch=? GROUP BY status', (r['id'],))})
                    for r in db.execute('SELECT * FROM batches WHERE deleted=0 ORDER BY position,created')]

    def batch(self, key):
        with self.db() as db:
            row = db.execute('SELECT * FROM batches WHERE id=?', (key,)).fetchone()
            if not row:
                self._missing('batch')
            from .enhancement import attach
            jobs = [self.job_row(j) for j in db.execute('SELECT * FROM jobs WHERE batch=? ORDER BY position', (key,))]
            if row['status']=='draft':
                attach(db,jobs)
                from .pose_alignment import attach as attach_pose
                attach_pose(db,jobs,self.data)
            return dict(row, jobs=jobs)

    def enhance(self, key, **kwargs):
        from .enhancement import schedule
        return schedule(self,key,**kwargs)

    def apply_enhancements(self, key, ids=None, workers=None):
        from .enhancement import apply
        return apply(self,key,ids,workers)

    def job_edit(self, key, revision, prompt=None, seed=None, shots=None, vram_gb=UNSET):
        with self.db(True) as db:
            row = db.execute('SELECT * FROM jobs WHERE id=?', (key,)).fetchone()
            if not row or row['dispatched'] or row['status'] not in ('draft', 'queued') or row['revision'] != int(revision):
                raise ValueError('Job changed or already dispatched; reload before editing')
            config = json.loads(row['config'])
            if config['kind'].endswith('_prompt'):
                raise ValueError('VLM jobs produce asset descriptions; edit those in the asset catalog')
            if config['kind']=='latent_decode' and (prompt is not None or seed is not None):
                raise ValueError('Latent Decode has no prompt or seed')
            if config['kind']=='storyboard':
                if prompt is not None or seed is not None:raise ValueError('Edit the prompts and seeds inside individual storyboard shots')
                from .native_job import validate_shots
                if shots is not None:
                    validate_shots(shots,set(config['asset_map']))
                    config['options']['shots']=shots
            elif shots is not None:raise ValueError('Only storyboard jobs have shots')
            if prompt is not None:
                if config.get('adapter')=='native':
                    if not isinstance(prompt,str) or not prompt.strip():raise ValueError('Prompt must not be empty')
                    if config['kind']=='native_long_video' and not config.get('comfy'):
                        from .continuity import compile_prompt
                        prompt=compile_prompt(prompt,config['frames'],config['options'],len(config.get('story_windows',[])))
                else:batch.validate_prompt(prompt, 'Hub final prompt', config['kind'], config['has_audio'])
                config['prompt'] = prompt
            if seed is not None:
                if not 0 <= int(seed) < 2**32:
                    raise ValueError('Invalid seed')
                config['seed'] = int(seed)
            if vram_gb is not UNSET:set_vram(config,vram_gb)
            # An edited, never-dispatched draft needs the current prompt reader.
            # Existing bundles and dispatched jobs remain immutable.
            from .transport import freeze_bundle
            config['machine']['bundle']=freeze_bundle(self.data)
            db.execute('UPDATE jobs SET config=?,revision=revision+1,updated=? WHERE id=?', (encode(config), time.time(), key))
        return self.job(key)

    def batch_resources(self, key, vram_gb):
        from .transport import freeze_bundle
        bundle=freeze_bundle(self.data)
        with self.db(True) as db:
            parent=db.execute('SELECT * FROM batches WHERE id=?',(key,)).fetchone()
            if not parent or parent['deleted'] or parent['status'] not in ('draft','queued','running'):
                raise ValueError('This group no longer accepts setting changes')
            rows=list(db.execute('SELECT * FROM jobs WHERE batch=? AND dispatched=0 AND skipped=0 AND status IN ("draft","queued")',(key,)))
            if not rows:raise ValueError('No undispatched jobs remain in this group')
            for row in rows:
                config=json.loads(row['config']);set_vram(config,vram_gb)
                config['machine']['bundle']=bundle
                db.execute('UPDATE jobs SET config=?,revision=revision+1,updated=? WHERE id=?',(encode(config),time.time(),row['id']))
        return self.batch(key)

    def job_stop(self, key, revision, active=False):
        with self.lifecycle_lock, self.db(True) as db:
            row=db.execute('SELECT j.*,b.status AS batch_status,b.deleted AS batch_deleted FROM jobs j JOIN batches b ON b.id=j.batch WHERE j.id=?',(key,)).fetchone()
            if not row or row['revision']!=int(revision):raise ValueError('Job changed; reload before stopping it')
            if row['batch_deleted'] or row['batch_status'] not in ('draft','queued','running'):
                raise ValueError('This group is already stopped or being cleared')
            if row['status'] in END or row['status']=='cancelling':raise ValueError('This job is already stopped or completed')
            if active:
                if not row['dispatched']:raise ValueError('Use skip for an undispatched job')
                status='cancelling'
            else:
                if row['dispatched'] or row['status'] not in ('draft','queued'):raise ValueError('Job was dispatched; use cancel to interrupt it')
                status='cancelled'
            db.execute('UPDATE jobs SET status=?,skipped=1,revision=revision+1,updated=? WHERE id=?',(status,time.time(),key))
        return self.job(key)

    def enqueue(self, key):
        with self.db(True) as db:
            group=db.execute('SELECT machine,kind FROM batches WHERE id=?',(key,)).fetchone()
            if group and TASKS.get(group['kind'],{}).get('adapter')=='vlm':
                self.vlm_machine(group['machine'])
            from .pose_alignment import pending as pending_pose
            if pending_pose(db,[r[0] for r in db.execute("SELECT id FROM jobs WHERE batch=? AND status='draft' AND skipped=0",(key,))]):
                raise ValueError('Wait for starting-pose alignment before enqueueing')
            pending = db.execute('''SELECT 1 FROM jobs t JOIN enhancements e ON e.target=t.id
                JOIN jobs w ON w.id=e.worker WHERE t.batch=? AND t.status='draft' AND t.skipped=0
                AND e.applied=0 AND w.status NOT IN ('succeeded','failed','cancelled')
                AND json_extract(w.config,'$.auto_apply')=1 LIMIT 1''',(key,)).fetchone()
            if pending:
                raise ValueError('Wait for automatic prompt enhancement to finish before enqueueing')
            if not db.execute('UPDATE batches SET status="queued" WHERE id=? AND status="draft" AND deleted=0', (key,)).rowcount:
                raise ValueError('Only drafts can be enqueued')
            db.execute('UPDATE jobs SET status="queued",updated=? WHERE batch=? AND status="draft"', (time.time(), key))
        return self.batch(key)

    def reorder(self, ids):
        if len(ids) != len(set(ids)):
            raise ValueError('Duplicate batch IDs')
        with self.db(True) as db:
            allowed = {r[0] for r in db.execute('SELECT id FROM batches WHERE deleted=0')}
            if set(ids) != allowed:
                raise ValueError('Order must include each visible batch exactly once')
            for position, key in enumerate(ids):
                db.execute('UPDATE batches SET position=? WHERE id=?', (position, key))
        return self.batches()

    def cancel(self, key, delete=False):
        with self.lifecycle_lock, self.db(True) as db:
            row=db.execute('SELECT * FROM batches WHERE id=?',(key,)).fetchone()
            if not row:self._missing('batch')
            if row['status'] in END:
                if delete:self._request_clear(db,key)
            else:
                started=db.execute('SELECT 1 FROM jobs WHERE batch=? AND dispatched=1',(key,)).fetchone()
                db.execute('UPDATE jobs SET status="cancelled",updated=? WHERE batch=? AND status IN ("draft","queued")', (time.time(), key))
                db.execute('UPDATE jobs SET status="cancelling",updated=? WHERE batch=? AND status NOT IN ("succeeded","failed","cancelled")', (time.time(), key))
                # A stopped running group remains in history, including its successful pairs.
                db.execute('UPDATE batches SET status=?,deleted=?,completed_at=? WHERE id=?',
                           ('cancelling' if started else 'cancelled',int(delete and not started),None if started else time.time(),key))
        return self.batch(key)

    @staticmethod
    def _request_clear(db,key):
        if db.execute('SELECT 1 FROM jobs WHERE batch=? AND status NOT IN ("succeeded","failed","cancelled")',(key,)).fetchone():
            raise ValueError('Wait for the job to stop and finish collecting before clearing it')
        db.execute('INSERT INTO cleanups VALUES(?,"pending",NULL,?) ON CONFLICT(batch) DO UPDATE SET status="pending",error=NULL,updated=excluded.updated',
                   (key,time.time()))

    def clear_completed(self):
        with self.lifecycle_lock, self.db(True) as db:
            keys=[r[0] for r in db.execute('SELECT id FROM batches WHERE deleted=0 AND status="succeeded"')]
            for key in keys:self._request_clear(db,key)
        return {'requested':len(keys),'ids':keys}

    def pause(self, key, paused):
        with self.db(True) as db:
            if not db.execute('UPDATE machines SET paused=? WHERE id=?', (int(paused), key)).rowcount:
                self._missing('machine')
        return self.machine(key)

    def run_once(self,key):
        # A single, explicitly requested job at a paused boundary. Keep the prior
        # group sticky after completion, even across a Hub restart.
        with self.db(True) as db:
            target=db.execute("SELECT machine FROM batches WHERE id=? AND deleted=0 AND status='queued'",(key,)).fetchone()
            if not target:raise ValueError('Choose a queued batch')
            machine=target[0]
            if not db.execute('SELECT paused FROM machines WHERE id=?',(machine,)).fetchone()[0]:
                raise ValueError('Pause dispatch first')
            if db.execute("SELECT count(*) FROM jobs WHERE batch=? AND status='queued'",(key,)).fetchone()[0]!=1:
                raise ValueError('Only a single queued job can run once')
            if db.execute('SELECT 1 FROM settings WHERE key=?',('once:'+machine,)).fetchone() or db.execute(
                '''SELECT 1 FROM batches b JOIN jobs j ON j.batch=b.id WHERE b.machine=? AND
                   (b.status='cancelling' OR j.status NOT IN ('draft','queued','succeeded','failed','cancelled'))''',(machine,)).fetchone():
                raise ValueError('Wait for an idle worker')
            prior=db.execute("SELECT id FROM batches WHERE machine=? AND status='running'",(machine,)).fetchone()
            if prior:db.execute("UPDATE batches SET status='queued' WHERE id=?",(prior[0],))
            db.execute("UPDATE batches SET status='running' WHERE id=?",(key,))
            db.execute('INSERT INTO settings VALUES(?,?)',('once:'+machine,encode([key,prior[0] if prior else None])))
        return self.batch(key)

    def shutdown(self, confirm):
        if confirm is not True:
            raise ValueError('Confirm shutdown to interrupt queued and running jobs')
        with self.lifecycle_lock, self.db(True) as db:
            now=time.time()
            db.execute("DELETE FROM settings WHERE key='restart_requested' OR key LIKE 'once:%'")
            db.execute("UPDATE pose_runs SET phase='stopped',error='Hub shutdown' WHERE phase IN ('aligning','enhancing')")
            db.execute("UPDATE story_runs SET phase='cancelled',updated=? WHERE phase IN ('enhancing','rendering')",(now,))
            queued=db.execute("UPDATE jobs SET status='cancelled',updated=? WHERE status='queued'",(now,)).rowcount
            active=db.execute("""UPDATE jobs SET status='cancelling',updated=?
                WHERE status NOT IN ('draft','cancelled','failed','succeeded')""",(now,)).rowcount
            db.execute("""UPDATE batches SET status='cancelling' WHERE status IN ('running','queued')""")
            db.execute("""UPDATE batches SET status='cancelled',completed_at=? WHERE status='cancelling'
                AND NOT EXISTS(SELECT 1 FROM jobs WHERE batch=batches.id AND status='cancelling')""",(now,))
            db.commit()
            self.closing.set()
        return dict(stopping=True,queued=queued,active=active)

    def claim(self, machine):
        with self.db(True) as db:
            if self.closing.is_set():
                row=db.execute("""SELECT j.* FROM jobs j JOIN batches b ON b.id=j.batch
                    WHERE b.machine=? AND j.status='cancelling' LIMIT 1""",(machine,)).fetchone()
                return self.job_row(row) if row else None
            once=db.execute('SELECT value FROM settings WHERE key=?',('once:'+machine,)).fetchone()
            if once:
                key,prior=json.loads(once[0])
                if not db.execute("SELECT 1 FROM batches WHERE id=? AND status IN ('running','cancelling')",(key,)).fetchone():
                    db.execute("UPDATE batches SET status='running' WHERE id=? AND status='queued' AND deleted=0",(prior,))
                    db.execute('DELETE FROM settings WHERE key=?',('once:'+machine,))
                    once=None
            # Active group is sticky; queue reordering never interleaves its pairs.
            row = db.execute('SELECT * FROM batches WHERE machine=? AND status IN ("running","cancelling") ORDER BY (id=?) DESC,created LIMIT 1', (machine,json.loads(once[0])[0] if once else '')).fetchone()
            paused = db.execute('SELECT paused FROM machines WHERE id=?', (machine,)).fetchone()[0]
            if not row:
                if paused:
                    return None
                row = db.execute('SELECT * FROM batches WHERE machine=? AND status="queued" AND deleted=0 ORDER BY position,created LIMIT 1', (machine,)).fetchone()
                if not row:
                    return None
                db.execute('UPDATE batches SET status="running" WHERE id=?', (row['id'],))
            active = db.execute('SELECT * FROM jobs WHERE batch=? AND status NOT IN ("draft","queued","succeeded","failed","cancelled") ORDER BY position LIMIT 1', (row['id'],)).fetchone()
            if active:
                return self.job_row(active)
            queued = db.execute('SELECT * FROM jobs WHERE batch=? AND status="queued" ORDER BY position LIMIT 1', (row['id'],)).fetchone()
            single=once and json.loads(once[0])[0]==row['id']
            if queued and (not paused or single) and row['status']!='cancelling':
                db.execute('UPDATE jobs SET status="starting",dispatched=1,updated=? WHERE id=?', (time.time(), queued['id']))
                return dict(self.job_row(queued), status='starting', dispatched=1)
            if not queued:
                statuses = {r[0] for r in db.execute('SELECT status FROM jobs WHERE batch=? AND NOT(skipped=1 AND status="cancelled")', (row['id'],))}
                all_statuses={r[0] for r in db.execute('SELECT status FROM jobs WHERE batch=?',(row['id'],))}
                stopped = row['status']=='cancelling' and all_statuses!={'succeeded'}
                final = 'cancelled' if stopped or not statuses else 'failed' if 'failed' in statuses else 'cancelled' if 'cancelled' in statuses else 'succeeded'
                db.execute('UPDATE batches SET status=?,completed_at=? WHERE id=?', (final,time.time(),row['id']))
                if single:
                    db.execute("UPDATE batches SET status='running' WHERE id=? AND status='queued' AND deleted=0",(json.loads(once[0])[1],))
                    db.execute('DELETE FROM settings WHERE key=?',('once:'+machine,))
        return None

    def update_job(self, key, status, remote=None, error=None):
        with self.db(True) as db:
            current = db.execute('SELECT status FROM jobs WHERE id=?', (key,)).fetchone()[0]
            if current == 'cancelling' and status not in END:
                status = 'cancelling'
            if status in ('succeeded','failed') and current!='cancelling' and remote and remote.get('suggestions'):
                from .enhancement import apply_completed
                apply_completed(db, key, remote)
            db.execute('UPDATE jobs SET status=?,remote=COALESCE(?,remote),error=?,updated=? WHERE id=?',
                       (status, encode(remote) if remote is not None else None, error, time.time(), key))

            if status=='succeeded' and current!='cancelling' and remote and remote.get('suggestions'):
                from .enhancement import enqueue_completed
                enqueue_completed(db,key)

    def apply_prompts(self, results):
        conflicts = []
        with self.db(True) as db:
            for item in results:
                if not self.merge_prompt(db, item):
                    conflicts.append(item)
        return conflicts

    @staticmethod
    def merge_prompt(db, item, missing_only=False):
        row = db.execute('SELECT * FROM assets WHERE id=?', (item['id'],)).fetchone()
        if not row:
            return False
        if row['deleted']:return True
        required = ['description'] + (['scene'] if row['category'] == 'ref_pics' else [])
        if missing_only:
            # The transaction protects a field-level compare-and-set. Editing a
            # different field while the VLM runs does not block a safe fill.
            fields = [f for f in item.get('missing_fields', []) if f in required and not row[f].strip()]
        else:
            if row['revision'] != item['revision']:
                return False
            fields = required
        if not fields:
            return True
        if any(not item.get(f, '').strip() for f in fields):
            raise ValueError('VLM result is missing a required prompt field')
        values = {field: item[field] if field in fields else row[field] for field in ('description', 'scene')}
        db.execute('UPDATE assets SET description=?,scene=?,revision=revision+1 WHERE id=?',
                   (values['description'], values['scene'], item['id']))
        return True

    def retry(self, key):
        with self.lifecycle_lock:
            return self._retry(key)

    def _retry(self, key):
        job = self.job(key)
        if job['config']['kind'] in ('character_prompt','motion_prompt','enhance_prompt'):
            self.vlm_machine(job['config']['machine']['id'],job['config'].get('route')=='magic')
        with self.db() as db:
            if db.execute('SELECT 1 FROM cleanups WHERE batch=?',(job['batch'],)).fetchone():
                raise ValueError('This group is being cleared or was cleared; create a new task instead')
        if job['status'] not in ('failed', 'cancelled'):
            raise ValueError('Only failed/cancelled jobs can be retried')
        if not job['dispatched']:
            with self.db(True) as db:
                current=db.execute('SELECT status,dispatched FROM jobs WHERE id=?',(key,)).fetchone()
                if current['dispatched'] or current['status'] not in ('failed','cancelled'):
                    raise ValueError('Job was restored or dispatched; reload before retrying')
                if db.execute('SELECT 1 FROM cleanups WHERE batch=?',(job['batch'],)).fetchone():
                    raise ValueError('This group is being cleared')
                parent=db.execute('SELECT status FROM batches WHERE id=?',(job['batch'],)).fetchone()[0]
                status='draft' if parent=='draft' else 'queued'
                db.execute('UPDATE jobs SET status=?,skipped=0,error=NULL,revision=revision+1,updated=? WHERE id=?',(status,time.time(),key))
                if status=='queued' and parent not in ('running','queued'):db.execute('UPDATE batches SET status="queued",completed_at=NULL,deleted=0 WHERE id=?',(job['batch'],))
            return self.job(key)
        from .transport import Transport
        transport = Transport(job['config']['machine'], self.data)
        transport.deploy()
        transport.rpc({'action': 'retry', 'id': key})
        with self.db(True) as db:
            db.execute('UPDATE jobs SET status="queued",skipped=0,error=NULL WHERE id=?', (key,))
            db.execute('UPDATE batches SET status="queued",completed_at=NULL,deleted=0 WHERE id=?', (job['batch'],))
        return self.job(key)

    def logs(self, key, offset=0):
        self.job(key)
        path = self.data / 'logs' / (key + '.log')
        if not path.exists():
            return {'text': '', 'offset': 0}
        with path.open('rb') as stream:
            stream.seek(max(0, int(offset)))
            raw = stream.read(65536)
            return {'text': raw.decode('utf-8', 'replace'), 'offset': stream.tell()}
