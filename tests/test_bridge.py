import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('bridge', ROOT/'bridge/resolve.py')
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class ResolverTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.cache = self.root / 'cache'
        self.sha = '1'*40
        self.old = '2'*40
        items = []
        for sha in [self.sha, self.old]:
            path = self.cache/sha/bridge.NAME
            for name in bridge.REQUIRED:
                p = path/name
                p.parent.mkdir(exist_ok=True, parents=True)
                p.write_text(sha)
            items.append(dict(sha=sha, files=bridge.inventory(path)))
        (self.cache/'versions.json').write_text(json.dumps(items))

    def test_choose_success_only(self):
        valid = dict(run_number=2, head_sha=self.sha, head_branch='main', status='completed',
                     event='push', conclusion='success', path='.github/workflows/validate.yml',
                     head_repository=dict(full_name=bridge.REPO))
        for change in (dict(head_branch='pr'), dict(event='pull_request'), dict(conclusion='failure'),
                       dict(head_repository=None), dict(status='in_progress'), dict(path='untrusted.yml')):
            invalid = dict(valid,run_number=3,head_sha=self.old,**change)
            self.assertEqual(bridge.choose([invalid,valid]),self.sha)
            with self.assertRaises(ValueError):
                bridge.choose([invalid])

    def test_offline_rollback_and_pin(self):
        self.assertEqual(bridge.resolve(self.cache,offline=True)['commit'],self.sha)
        self.assertEqual(bridge.resolve(self.cache,rollback=True)['commit'],self.old)
        self.assertEqual(bridge.resolve(self.cache,offline=True)['commit'],self.old)
        self.assertEqual(bridge.resolve(self.cache,pin=self.sha)['commit'],self.sha)
        with self.assertRaises(ValueError):
            bridge.resolve(self.cache,pin='main')

    def test_corruption_and_network(self):
        (self.cache/self.sha/bridge.NAME/'SKILL.md').write_text('drift')
        with patch.object(bridge,'latest',side_effect=OSError('offline')):
            result = bridge.resolve(self.cache)
            self.assertEqual(result['commit'],self.old)
            self.assertTrue(result['warnings'])
        with self.assertRaises(ValueError):
            bridge.resolve(self.cache,pin=self.sha)
        with self.assertRaises(ValueError):
            bridge.resolve(self.root/'empty',offline=True)

    def test_export_git_blobs_only(self):
        git = lambda *args: bridge.git(self.root,*args)
        git('init','--template=')
        for src in bridge.REQUIRED:
            path = self.root/bridge.NAME/src
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(src)
        git('add',bridge.NAME)
        def commit():
            git('-c','user.name=Tester','-c','user.email=test@example.invalid','commit','-m','test')
            return git('rev-parse','HEAD').decode().strip()
        head = commit()
        bridge.export(self.root,head,self.root/'good')
        self.assertEqual(set(bridge.inventory(self.root/'good')),bridge.REQUIRED)
        (self.root/bridge.NAME/'linked').symlink_to('SKILL.md')
        git('add',bridge.NAME)
        with self.assertRaises(ValueError):
            bridge.export(self.root,commit(),self.root/'bad')
