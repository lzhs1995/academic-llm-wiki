"""Exercise the public sample after moving it to a different vault."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
FILES = (
    'config/research-progress.json', 'wiki/status/projects/demo-panel.md',
    'reports/demo/family-panel.md', '00_研究总控台.md',
    'tools/research-progress.py', 'tools/research-watch.py',
)


class ProgressDemoTest(unittest.TestCase):
    def test_relocated_demo_report_review_and_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            vault = Path(temp).resolve() / '演示 vault'
            for rel in FILES:
                target = vault / rel
                target.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(ROOT / rel, target)
            config = json.loads((vault / FILES[0]).read_text())
            self.assertEqual(config['demo-panel']['watch'], [FILES[2]])
            page, report, home = (vault / name for name in FILES[1:4])

            def invoke(*args):
                result = subprocess.run(
                    [sys.executable, '-B', str(vault / FILES[4]), *args],
                    cwd=temp, check=True, capture_output=True, text=True,
                )
                return json.loads(result.stdout)

            original = home.read_bytes()
            preview = invoke()
            self.assertFalse(preview['homepage_changed'])
            self.assertEqual(preview['projects']['demo-panel']['issues'], [])
            self.assertFalse((vault / '.vault-meta').exists())
            before = page.read_bytes()
            report.write_text(report.read_text() + '\n已收到名册，等待核对。\n')
            self.assertTrue(invoke()['homepage_changed'])
            self.assertEqual(home.read_bytes(), original)
            self.assertEqual(invoke('--write')['new_candidates'], ['demo-panel'])
            self.assertIn('> **待核对**', home.read_text())
            self.assertEqual(before, page.read_bytes())
            self.assertEqual(invoke('--write')['new_candidates'], [])
            page.write_text(page.read_text().replace('项目负责人回查乙家', '负责人收到名册，将核对乙家'))
            stamp = invoke()['projects']['demo-panel']['stamp']
            reviewed = invoke('--write', '--review', 'demo-panel', stamp)
            self.assertFalse(reviewed['projects']['demo-panel']['issues'])
            self.assertFalse(invoke('--write')['homepage_changed'])
            self.assertIn('负责人收到名册', home.read_text())
            self.assertNotIn('> **待核对**', home.read_text())
            self.assertFalse(invoke()['homepage_changed'])
