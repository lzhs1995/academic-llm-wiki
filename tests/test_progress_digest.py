from pathlib import Path
import json
import os
import runpy
import tempfile
import unittest

api = runpy.run_path(str(Path(__file__).resolve().parents[1]/'tools/research-progress.py'))
refresh = api['refresh']


class DigestTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root/'00_研究总控台.md'
        self.home.write_text('preserve\n'+api['START']+'\n'+api['END']+'\nkeep')
        self.config = self.root/'config/research-progress.json'
        self.config.parent.mkdir()
        self.config.write_text(json.dumps({'demo':dict(title='demo', id='a',watch=['report*.md'])}))
        self.report = self.root/'report.md'
        self.report.write_text('sample')
        self.project = self.root/'wiki/status/projects/demo.md'
        self.project.parent.mkdir(parents=True)
        self.project.write_text('---\nproject_id: a\nmaintenance_owner: writer\nchecked_at: 2026-01-01\nsource_as_of: today\n---\n# Demo\n\n'+'\n'.join('- **'+key+'** entry' for key in api['KEYS'])+'\n')

    def approve(self):
        key = refresh(self.root)['projects']['demo']['stamp']
        return refresh(self.root, True, review=('demo',key))

    def test_preview_and_idempotent_write(self):
        first = refresh(self.root)
        self.assertFalse((self.root/'.vault-meta').exists())
        self.assertEqual(first['new_candidates'], ['demo'])
        refresh(self.root,True)
        stamp = self.home.stat().st_mtime_ns
        second = refresh(self.root,True)
        self.assertFalse(second['homepage_changed'])
        self.assertEqual(second['new_candidates'],[])
        self.assertEqual(stamp,self.home.stat().st_mtime_ns)
        self.assertTrue(self.home.read_text().startswith('preserve'))
        self.assertTrue(self.home.read_text().endswith('keep'))

    def test_semantic_review_is_explicit(self):
        self.approve()
        self.assertFalse(refresh(self.root)['projects']['demo']['issues'])
        os.utime(self.report,None)
        self.assertFalse(refresh(self.root)['projects']['demo']['issues'])
        self.report.write_text('new result')
        key=refresh(self.root)['projects']['demo']['stamp']
        self.report.write_text('replaced')
        with self.assertRaises(ValueError):
            refresh(self.root,True,review=('demo',key))
        refresh(self.root, True)
        self.assertIn('待核对',self.home.read_text())
        self.approve()
        refresh(self.root,True)
        self.assertNotIn('> **待核对**',self.home.read_text())

    def test_new_file(self):
        self.approve()
        (self.root/'report2.md').write_text('a second stage')
        self.assertTrue(refresh(self.root)['projects']['demo']['issues'])

    def test_loss_of_evidence(self):
        self.report.unlink()
        with self.assertRaises(ValueError): self.approve()
        self.assertIn('交付依据不可读',refresh(self.root)['projects']['demo']['issues'])

    def test_missing_answer_or_owner(self):
        for item in ('待决定', 'maintenance_owner','project_id','source_as_of','checked_at'):
            original=self.project.read_text()
            self.project.write_text(original.replace(item,'absent'))
            with self.assertRaises(ValueError): self.approve()
            self.project.write_text(original)

    def test_protect_manual_homepage(self):
        self.home.write_text('manual')
        with self.assertRaises(ValueError): refresh(self.root, True)
        self.assertEqual(self.home.read_text(),'manual')

    def test_no_linked_target(self):
        self.report.unlink()
        self.report.symlink_to(self.config)
        with self.assertRaises(ValueError): self.approve()

    def test_later_record_below_summary(self):
        self.approve()
        self.project.write_text(self.project.read_text()+'\n## New facts\n')
        self.assertTrue(refresh(self.root)['projects']['demo']['issues'])

    def test_bad_page_id(self):
        self.config.write_text(json.dumps({'../demo':dict(title='x',id='a',watch=['report*.md'])}))
        with self.assertRaises(ValueError):refresh(self.root, True)
