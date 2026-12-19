import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tela_hub.maintenance import prune_releases


class EngineRetention(unittest.TestCase):
    def test_only_older_unreferenced_installations_are_removed(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/'releases'
            def install(tag):
                directory=root/tag/'windows-x86_64-cu128'
                directory.mkdir(parents=True)
                (directory/'installation.json').write_text(json.dumps(dict(release=tag,executable='tela.exe')))
                exe=directory/'tela.exe'
                exe.touch()
                return str(exe)
            protected,old,rollback,current,newer=map(install,['v0.5.18','v0.5.20','v0.5.22','v0.5.25','v0.5.26'])
            (root/'v0.5.17').mkdir()
            active=dict(tela=current,engine_home=tmp)
            self.assertEqual([],prune_releases(active,current,[]))
            self.assertEqual(['v0.5.20'],prune_releases(active,rollback,[protected]))
            self.assertFalse(Path(old).exists())
            for p in (protected,rollback,current,newer,root/'v0.5.17'):
                self.assertTrue(Path(p).exists())
