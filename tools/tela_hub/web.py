"""Loopback-only HTTP UI/API and seekable media, using the Python standard library."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import logging
import mimetypes
import os
from pathlib import Path
import re
import socket
import quiet_process as subprocess
import threading
import tempfile
from urllib.parse import parse_qs, urlparse, unquote
import uuid

from .core import Hub
from .dispatch import Dispatcher
from .service import Service
from .artifacts import result_path

STATIC = Path(__file__).with_name('static')
STATIC_NAMES = {'/designer.js':'designer.js','/media.js':'media.js','/studio.js':'studio.js','/studio.css':'studio.css','/stories.js':'stories.js',
                '/':'index.html','/index.html':'index.html','/app.js':'app.js','/style.css':'style.css',
                '/Inter.ttf':'Inter.ttf','/i18n.js':'i18n.js','/i18n-en.json':'i18n-en.json'}
THUMB_LOCK = threading.Semaphore(1)


def open_media(path):
    """Allow the Shell to move a result while a browser is buffering it."""
    if os.name != 'nt':
        return path.open('rb')
    import ctypes as ct
    from ctypes import wintypes as wt
    import msvcrt

    kernel = ct.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE)
    create.restype = wt.HANDLE
    # GENERIC_READ, FILE_SHARE_READ | WRITE | DELETE, OPEN_EXISTING
    handle = create(str(path), 0x80000000, 1 | 2 | 4, None, 3, 0, None)
    if handle == wt.HANDLE(-1).value:
        raise ct.WinError(ct.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle(wt.HANDLE(handle))
        raise
    return os.fdopen(fd, 'rb')


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != 'nt'

    def __init__(self, *args, **kwargs):
        # Load native planning and the frozen worker sources at the same
        # revision, before an in-place update can add new imports.
        from . import native_job, transport
        # Backend modules live until restart. Keep their HTML/JS/CSS together,
        # rather than serving newer frontend code against old API operations.
        self.static_files={name:(STATIC/name).read_bytes() for name in set(STATIC_NAMES.values())
                           if (STATIC/name).is_file()}
        super().__init__(*args, **kwargs)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        # Polling and media byte ranges should not grow the server log forever.
        if str(args[1])[:1] in ('4', '5'):
            logging.warning(fmt, *args)

    @property
    def hub(self):
        return self.server.service.hub

    def json(self, code, data):
        raw = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(raw)

    def allowed_host(self):
        return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}')

    def file(self, path, cache=False, content=None):
        size = len(content) if content is not None else path.stat().st_size
        start, end = 0, size - 1
        range_header = self.headers.get('Range')
        code = 200
        if range_header:
            match = re.fullmatch(r'bytes=(\d*)-(\d*)', range_header)
            if not match or not any(match.groups()):
                return self.json(416, {'error': 'Unsupported range'})
            left, right = match.groups()
            if left:
                start = int(left)
                end = min(int(right) if right else end, end)
            else:
                start = max(0, size - int(right))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header('Content-Range', f'bytes */{size}')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            code = 206
        self.send_response(code)
        self.send_header('Content-Type', mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(max(0, end - start + 1)))
        if code == 206:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.send_header('Cache-Control', 'private, max-age=86400' if cache else 'no-cache')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; style-src 'self'; script-src 'self'; font-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        if self.command == 'HEAD':
            return
        with (io.BytesIO(content) if content is not None else open_media(path)) as stream:
            stream.seek(start)
            remain = end - start + 1
            while remain > 0:
                raw = stream.read(min(remain, 256 << 10))
                if not raw:
                    break
                self.wfile.write(raw)
                remain -= len(raw)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            if not self.allowed_host():
                return self.json(403, {'error': 'Loopback Host required'})
            url = urlparse(self.path)
            parts = [unquote(x) for x in url.path.split('/') if x]
            if url.path == '/api/bootstrap':
                return self.json(200, {'token': self.hub.token(), 'data': str(self.hub.data), 'version': 1})
            if url.path == '/api/health':
                status={'ok':True, 'data':str(self.hub.data), 'pid':os.getpid()}
                if self.hub.closing.is_set():
                    with self.hub.db() as db:
                        status['pending']=db.execute("SELECT COUNT(*) FROM jobs WHERE status='cancelling'").fetchone()[0]
                return self.json(200,status)
            if len(parts)==3 and parts[:2]==['media','pack']:
                from .packs import archive
                item=self.hub.asset_read(parts[2])
                if 'pack' not in item['info']:raise ValueError('Expected a pack')
                with tempfile.TemporaryDirectory(dir=self.hub.data) as tmp:
                    path=Path(tmp)/'pack.zip'
                    archive(self.hub.data,item,path)
                    return self.file(path)
            if len(parts)==4 and parts[:2]==['media','member']:
                from .agent import blob_name
                members=self.hub.asset(parts[2])['info']['pack']['members']
                index=int(parts[3])
                if not 0<=index<len(members):raise ValueError('Invalid member')
                return self.file(self.hub.data/'blobs'/blob_name(members[index]['blob']),cache=True)
            if len(parts) == 3 and parts[:2] == ['media', 'asset']:
                asset = self.hub.asset(parts[2])
                return self.file(self.hub.data / 'blobs' / asset['blob'], cache=True)
            if len(parts) == 3 and parts[:2] == ['media', 'thumb']:
                asset = self.hub.asset(parts[2])
                target = self.hub.data / 'thumbs' / (asset['id'] + '.jpg')
                if not target.exists():
                    with THUMB_LOCK:
                        if not target.exists():
                            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-threads', '1', '-i',
                                            str(self.hub.data / 'blobs' / asset['blob']), '-frames:v', '1',
                                            '-filter_threads', '1', '-vf', 'scale=220:180:force_original_aspect_ratio=decrease',
                                            '-threads', '1', str(target)], capture_output=True, check=True, timeout=20)
                return self.file(target, cache=True)
            if len(parts) == 4 and parts[:2] == ['media', 'result']:
                self.hub.job(parts[2])
                if parts[3] not in ('output.mp4','output.png','output.wav','output.safetensors','comparison.mp4','mask.mp4'):
                    raise ValueError('Unknown result')
                return self.file(result_path(self.hub.data, parts[2], parts[3]), cache=True)
            if len(parts)==3 and parts[:2]==['media','character']:
                from .bridge import thumbnail
                raw=thumbnail(parts[2])
                self.send_response(200)
                self.send_header('Content-Type','image/jpeg')
                self.send_header('Cache-Control','private,max-age=86400')
                self.send_header('Content-Length',str(len(raw)))
                self.end_headers()
                if self.command!='HEAD':self.wfile.write(raw)
                return
            if len(parts)==3 and parts[:2]==['media','story']:
                from .agent import safe_id,linked
                target=self.hub.data/'results'/('story_'+safe_id(parts[2])+'.mp4')
                if linked(target):raise ValueError('Invalid story result')
                return self.file(target,cache=True)
            if url.path in STATIC_NAMES:
                name=STATIC_NAMES[url.path]
                content=self.server.static_files.get(name)
                if content is None:raise FileNotFoundError('UI file unavailable: '+name)
                return self.file(STATIC/name,content=content)
            self.json(404, {'error': 'Not found'})
        except (ValueError, FileNotFoundError) as exc:
            self.json(404, {'error': str(exc)})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as exc:
            logging.exception('GET failed')
            self.json(500, {'error': str(exc)})

    def do_POST(self):
        temp = None
        try:
            origin = self.headers.get('Origin')
            if not self.allowed_host() or (origin and origin not in (f'http://127.0.0.1:{self.server.server_port}', f'http://localhost:{self.server.server_port}')):
                return self.json(403, {'error': 'Same-origin access required'})
            import hmac
            if not hmac.compare_digest(self.headers.get('X-Hub-Token', ''), self.hub.token()):
                return self.json(403, {'error': 'Hub token required'})
            length = int(self.headers.get('Content-Length', '0'))
            url = urlparse(self.path)
            if url.path in ('/api/upload','/api/pack'):
                if not 0 < length <= 10 << 30:
                    raise ValueError('Upload must be between 1 byte and 10 GiB')
                query = parse_qs(url.query)
                name = query['name'][0]
                category = query['category'][0]
                temp = self.hub.data / ('upload-' + uuid.uuid4().hex + (Path(name).suffix if url.path=='/api/upload' else '.pack'))
                with temp.open('wb') as stream:
                    remaining = length
                    while remaining:
                        raw = self.rfile.read(min(1 << 20, remaining))
                        if not raw:
                            raise ValueError('Upload was interrupted')
                        stream.write(raw)
                        remaining -= len(raw)
                if url.path=='/api/pack':
                    from .packs import unpack_upload
                    with tempfile.TemporaryDirectory(dir=self.hub.data) as tmp, temp.open('rb') as stream:
                        paths=unpack_upload(stream,Path(tmp))
                        result=self.server.service.call('assets.pack',dict(paths=paths,name=name,category=category))
                else:
                    result = self.hub.asset_import(temp, category, name=name, original='browser upload: ' + name,
                        task_only=query.get('scope')==['task'])
            elif url.path == '/api/call':
                if not 0 < length <= 8 << 20:
                    raise ValueError('Invalid JSON request size')
                data = json.loads(self.rfile.read(length))
                result = self.server.service.call(data['op'], data.get('args'))
            else:
                return self.json(404, {'error': 'Not found'})
            self.json(200, {'result': result})
        except (ValueError, KeyError) as exc:
            self.json(400, {'error': str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            logging.exception('Operation failed')
            self.json(500, {'error': str(exc)})
        finally:
            if temp:
                temp.unlink(missing_ok=True)


def serve(data, port):
    hub = Hub(data)
    hub.bootstrap()
    logging.basicConfig(filename=hub.data / 'server.log', level=logging.INFO,
                        format='%(asctime)s %(levelname)s %(message)s')
    # Cross-process data-directory lock, in addition to the listening-port lock.
    guard = (hub.data / 'server.lock').open('a+b')
    guard.seek(0)
    if os.name == 'nt':
        import msvcrt
        if guard.read(1) == b'':
            guard.write(b'0')
            guard.flush()
        guard.seek(0)
        msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    server = Server(('127.0.0.1', port), Handler)
    server.service = Service(hub, port)
    from .artifacts import migrate_results
    migrate_results(hub.data)
    from .story_flow import recover
    recover(hub)
    dispatch = Dispatcher(hub)
    dispatch.start()
    def restart_watch():
        import time
        while not dispatch.stop.is_set():
            if hub.closing.wait(1):
                # Keep the normal cancellation RPC and collection path alive.
                # Unreachable workers stay reserved for reconciliation on restart.
                deadline=time.monotonic()+45
                while True:
                    with hub.db(True) as db:
                        db.execute("DELETE FROM settings WHERE key='restart_requested'")
                        db.execute("""UPDATE batches SET status='cancelled',completed_at=? WHERE status='cancelling'
                            AND NOT EXISTS(SELECT 1 FROM jobs WHERE batch=batches.id AND status='cancelling')""",(time.time(),))
                        pending=db.execute("SELECT count(*) FROM jobs WHERE status='cancelling'").fetchone()[0]
                    if not pending:
                        time.sleep(.6)  # Let the caller receive confirmation before closing HTTP.
                        break
                    if time.monotonic()>deadline:
                        logging.warning('Shutdown with %d unconfirmed cancellations',pending)
                        break
                    time.sleep(.5)
                server.shutdown()
                return
            with hub.db(True) as db:
                wanted=db.execute('SELECT value FROM settings WHERE key="restart_requested"').fetchone()
                if wanted:
                    db.execute('DELETE FROM settings WHERE key="restart_requested"')
            if wanted and not hub.closing.is_set():
                import sys
                from .agent import detached,process_stamp
                detached([sys.executable,'-m','tela_hub','--data',str(hub.data),'--port',str(port),
                          '_restart','--old-pid',str(os.getpid()),'--stamp',process_stamp(os.getpid()) or ''],hub.data/'restart.log')
                server.shutdown()
                return
    threading.Thread(target=restart_watch,daemon=True).start()
    try:
        server.serve_forever(poll_interval=1)
    finally:
        dispatch.stop.set()
        server.server_close()
        guard.close()
