"""Keep UI assets on the same startup revision as the running backend."""
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from tela_hub import web
from tela_hub.core import Hub
from tela_hub.service import Service


class RuntimeUITests(unittest.TestCase):
    def test_worker_snapshot_does_not_mix_live_checkout_with_old_manifest(self):
        from tela_hub.transport import freeze_bundle
        first=freeze_bundle(self.root/'before')
        with patch.object(Path,'read_bytes',side_effect=AssertionError('read newer checkout')):
            second=freeze_bundle(self.root/'after')
        self.assertEqual(first,second)
        folder=self.root/'after'/'bundles'/second
        for name in ('native_job.py','latent.py','continuity.py'):
            self.assertTrue((folder/name).is_file())

    def start(self, static):
        with patch.object(web,'STATIC',static):
            server=web.Server(('127.0.0.1',0),web.Handler)
        server.service=Service(Hub(self.root/'data'),server.server_port)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        return f'http://127.0.0.1:{server.server_port}'

    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='hub-runtime-ui-')
        self.addCleanup(temporary.cleanup);self.root=Path(temporary.name)

    def test_running_server_keeps_startup_html_and_scripts_after_source_changes(self):
        static=self.root/'static';static.mkdir()
        html=b'<script defer src="/app.js"></script>'
        (static/'index.html').write_bytes(html)
        (static/'app.js').write_bytes(b'const revision="old backend";')
        with patch.object(web,'STATIC',static):
            base=self.start(static)
            # A source update introduces a new frontend module. The already
            # running backend must retain the old, compatible HTML and script.
            (static/'index.html').write_bytes(b'<script src="/media.js"></script>')
            (static/'app.js').write_bytes(b'const revision="new backend";')
            (static/'media.js').write_bytes(b'const futureFeature=true;')
            with urlopen(base+'/',timeout=3) as response:self.assertEqual(html,response.read())
            with urlopen(base+'/app.js',timeout=3) as response:self.assertIn(b'old backend',response.read())

    def test_restarting_server_loads_updated_files_and_supports_head(self):
        static=self.root/'static';static.mkdir()
        (static/'index.html').write_bytes(b'<script src="/media.js"></script>')
        (static/'media.js').write_bytes(b'new image viewer')
        with patch.object(web,'STATIC',static):
            base=self.start(static)
            with urlopen(base+'/media.js',timeout=3) as response:
                self.assertEqual(b'new image viewer',response.read())
                self.assertIn("script-src 'self'",response.headers['Content-Security-Policy'])
            with urlopen(Request(base+'/media.js',method='HEAD'),timeout=3) as response:
                self.assertEqual(b'',response.read());self.assertEqual('16',response.headers['Content-Length'])

    def test_every_script_and_stylesheet_referenced_by_real_index_is_served(self):
        base=self.start(web.STATIC)
        with urlopen(base+'/',timeout=3) as response:html=response.read().decode()
        urls=re.findall(r'(?:src|href)="(/[^"#]+\.(?:js|css))"',html)
        self.assertIn('/media.js',urls)
        for url in urls:
            with self.subTest(url=url),urlopen(base+url,timeout=3) as response:
                self.assertEqual(200,response.status);self.assertTrue(response.read())


if __name__=='__main__':unittest.main()
