"""All enrollment, discovery and concurrency tests stay inside temporary vaults."""
import concurrent.futures
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
import source_registry
import wiki_checks

module = importlib.util.spec_from_file_location('auto_deposit_watch', TOOLS / 'research-watch.py')
watch = importlib.util.module_from_spec(module)
sys.modules[module.name] = watch
module.loader.exec_module(watch)
progress = runpy.run_path(str(TOOLS / 'research-progress.py'))


class DepositCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / 'vault'
        self.parent = base / 'research'
        self.work = self.parent / 'test-project'
        self.work.mkdir(parents=True)
        self.inbox = self.root / '.vault-meta/research-inbox'
        self.cfg = self.root / 'config/research-progress.json'
        self.cfg.parent.mkdir(parents=True)
        self.cfg.write_text('{}')
        self.policy = self.cfg.with_name('research-discovery.json')
        self.policy.write_text(json.dumps(dict(parents=[str(self.parent)])))
        self.home = self.root / '00_研究总控台.md'
        self.home.write_text('保留首页\n' + progress['START'] + '\n' + progress['END'] + '\n保留尾部')
        self.nav = self.root / 'wiki/index.md'
        self.nav.parent.mkdir()
        self.nav.write_text('# Wiki\n\n## 项目与研究共识\n\n## 论文资产\n')
        self.page = self.root / 'wiki/status/projects/demo.md'
        self.report = self.work / 'HANDOFF-1.md'
        self.report.write_text('# Test\nStage 1 completed.\n')
        self.receipt = self.work / 'CLOSEOUT.json'
        self.receipt.write_text(json.dumps(dict(controller='test:w1:p1', task='abc', project_id='demo-id',
                                                root=str(self.work), formal_delivery=True)))
        self.spec = dict(key='demo', id='demo-id', maintenance_owner='test:w1:p1', title='演示项目',
                         source_as_of='2026-12-15', checked_at='2026-12-16T11:30:00+08:00',
                         roots=[str(self.work)], controller_receipt=str(self.receipt),
                         evidence=[str(self.report), str(self.receipt)], answers={q: '回答' + q for q in watch.QUESTIONS})
        for name, value in [('VAULT', self.root), ('DEFAULT_CONFIG', self.root / 'config/research-watch.json')]:
            patch = mock.patch.object(watch, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            code = watch.main(list(args))
        return code, json.loads(out.getvalue())

    def publish(self):
        return watch.register_project(self.spec, write=True)

class RegistrationTests(DepositCase):
    def register(self, spec=None):
        return watch.register_project(self.spec if spec is None else spec, write=True)

    def projects(self):
        return json.loads(self.cfg.read_text())

    def ledger(self):
        return self.root / '.vault-meta/research-inbox/registrations/demo.json'

    def candidate_files(self):
        return {p.name: p.read_bytes() for p in
                (self.root / '.vault-meta/research-inbox/items').glob('*.json')}

    def test_first_delivery_preview_then_publish_after_unlock(self):
        def files():
            return {p.relative_to(self.root): p.read_bytes()
                    for p in self.root.rglob('*') if p.is_file()}
        before = files()
        preview = watch.register_project(self.spec)
        self.assertEqual(preview['result'], 'preview')
        self.assertEqual(files(), before)
        refresh = watch.refresh_progress
        observed = []

        def real_refresh(*args, **kwargs):
            # Acquiring the same non-blocking lock proves registration released it.
            with watch.inbox_lock(self.root / '.vault-meta/research-inbox', True):
                observed.append(json.loads(self.ledger().read_text())['phase'])
                self.assertTrue(self.page.is_file())
                self.assertIn('demo', self.projects())
            return refresh(*args, **kwargs)

        with mock.patch.object(watch, 'refresh_progress', side_effect=real_refresh):
            result = self.register()
        self.assertEqual(observed, ['complete'])
        self.assertEqual((result['result'], result['status']), ('registered', 'refreshed'))
        cfg = self.projects()['demo']
        self.assertEqual(cfg['id'], 'demo-id')
        self.assertCountEqual(cfg['watch'], self.spec['evidence'])
        self.assertCountEqual(cfg['roots'], self.spec['roots'])
        row = progress['inspect_project'](self.root, 'demo', cfg)
        self.assertEqual(row['answers'], self.spec['answers'])
        self.assertEqual(row['date'], self.spec['checked_at'][:10])
        self.assertIn(self.spec['maintenance_owner'], self.page.read_text())
        self.assertIn(self.spec['title'], self.home.read_text())
        self.assertIn('wiki/status/projects/demo|', (self.root / 'wiki/index.md').read_text())
        self.assertIn('needs_review', self.page.read_text())
        manifest = json.loads((self.root / 'sources/manifest.json').read_text())
        source_id = 'src-' + hashlib.sha256(b'project-registration/demo').hexdigest()[:20]
        version, = manifest['sources'][source_id]['versions']
        snapshot = (self.root / version['snapshot_path']).read_bytes()
        self.assertIn(version['version'], self.page.read_text())
        self.assertEqual(hashlib.sha256(snapshot).hexdigest(), version['extracted_sha256'])
        self.assertEqual(json.loads(snapshot)['files'], {
            p: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in cfg['watch']})

    def test_five_existing_entries_survive_sixth_registration(self):
        old = {}
        pages = {}
        for i in range(5):
            key = 'prior-' + str(i)
            path = self.page.with_name(key + '.md')
            path.parent.mkdir(parents=True, exist_ok=True)
            body = '\n'.join('- **' + q + '** 既有答复' for q in watch.QUESTIONS)
            text = (f'---\nproject_id: old-{i}\nmaintenance_owner: original\n'
                    f'checked_at: 2026-01-01\nsource_as_of: 2026-01-01\n---\n{body}\n')
            path.write_text(text)
            pages[path] = text
            report = self.root / (key + '.md')
            report.write_text('existing handoff')
            old[key] = dict(id='old-' + str(i), title='旧项目' + str(i), watch=[report.name])
        self.cfg.write_text(json.dumps(old))
        self.assertEqual(self.register()['status'], 'refreshed')
        now = self.projects()
        self.assertEqual(len(now), 6)
        self.assertEqual({k: now[k] for k in old}, old)
        self.assertEqual({p: p.read_text() for p in pages}, pages)
        self.assertEqual(set(progress['refresh'](self.root, False, watch=watch)['projects']), set(now))

    def test_identical_delivery_is_idempotent_even_if_evidence_reordered(self):
        self.assertEqual(self.register()['result'], 'registered')
        paths = (self.cfg, self.page, self.home, self.ledger(), self.root / 'wiki/index.md',
                 self.root / 'sources/manifest.json')
        before = {p: p.read_bytes() for p in paths}
        candidates = self.candidate_files()
        again = copy.deepcopy(self.spec)
        again['evidence'].reverse()
        self.assertEqual(self.register(again)['result'], 'duplicate')
        self.assertEqual({p: p.read_bytes() for p in paths}, before)
        self.assertEqual(self.candidate_files(), candidates)

    def test_simultaneous_same_project_publishes_once(self):
        barrier = threading.Barrier(2, timeout=10)

        def attempt():
            spec = copy.deepcopy(self.spec)
            barrier.wait()
            try:
                return self.register(spec)['result']
            except watch.WatchError as exc:
                if '另一监测或收尾入队正在运行' not in str(exc):
                    raise
                return 'busy'

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(attempt) for _ in range(2)]
            results = [f.result(timeout=20) for f in futures]
        self.assertEqual(results.count('registered'), 1, results)
        self.assertIn(next(s for s in results if s != 'registered'), ('duplicate', 'busy'))
        self.assertEqual(self.register()['result'], 'duplicate')
        self.assertEqual(list(self.projects()), ['demo'])
        self.assertEqual(json.loads(self.ledger().read_text())['phase'], 'complete')
        self.assertEqual((self.root / 'wiki/index.md').read_text().count('wiki/status/projects/demo|'), 1)

    def interrupt_at(self, target, *, after=False):
        real_write = watch.atomic_write
        interruptions = []

        def write(path, data, root, expected):
            if path == target and not interruptions:
                if path == self.cfg:
                    self.assertTrue(self.page.exists())
                if after:
                    real_write(path, data, root, expected)
                interruptions.append(path)
                raise OSError('fixture interrupted publication')
            return real_write(path, data, root, expected)

        with mock.patch.object(watch, 'atomic_write', side_effect=write):
            with self.assertRaisesRegex(OSError, 'fixture interrupted publication'):
                self.register()
        self.assertEqual(interruptions, [target])
        self.assertEqual(json.loads(self.ledger().read_text())['phase'], 'prepared')
        with watch.inbox_lock(self.root / '.vault-meta/research-inbox', True):
            self.assertFalse(any(self.root.rglob('.watch-*')))

    def assert_recovery(self):
        resumed = self.register()
        self.assertEqual((resumed['result'], resumed['status']), ('registered', 'refreshed'))
        self.assertTrue(resumed['resumed'])
        self.assertEqual(json.loads(self.ledger().read_text())['phase'], 'complete')
        self.assertEqual(list(self.projects()), ['demo'])
        self.assertEqual(self.register()['result'], 'duplicate')

    def test_interruption_before_page_write_recovers(self):
        self.interrupt_at(self.page)
        self.assertFalse(self.page.exists())
        self.assertEqual(self.projects(), {})
        self.assert_recovery()

    def test_interruption_before_configuration_write_recovers(self):
        self.interrupt_at(self.cfg)
        self.assertTrue(self.page.exists())
        self.assertEqual(self.projects(), {})
        self.assert_recovery()

    def test_interruption_after_configuration_write_recovers(self):
        self.interrupt_at(self.cfg, after=True)
        self.assertIn('demo', self.projects())
        self.assert_recovery()

    def test_resume_does_not_replace_page_edited_by_another_owner(self):
        self.interrupt_at(self.cfg)
        self.page.write_text('原主控后续核定，须保留\n')
        self.assertEqual(self.register()['result'], 'candidate')
        self.assertEqual(self.projects(), {})
        self.assertEqual(self.page.read_text(), '原主控后续核定，须保留\n')

    def test_resume_does_not_replace_configuration_changed_in_between(self):
        self.interrupt_at(self.cfg)
        other = {'parallel': dict(id='prior-id', title='并发登记', watch=[])}
        self.cfg.write_text(json.dumps(other))
        self.assertEqual(self.register()['result'], 'candidate')
        self.assertEqual(self.projects(), other)

    def test_refresh_failure_does_not_undo_registration(self):
        with mock.patch.object(watch, 'refresh_progress', return_value={'error': 'fixture refresh'}):
            result = self.register()
        self.assertEqual((result['result'], result['status']), ('registered', 'refresh_failed'))
        self.assertEqual(result['error'], 'fixture refresh')
        self.assertIn('demo', self.projects())
        self.assertTrue(self.page.is_file())
        retry = self.register()
        self.assertEqual((retry['result'], retry['status']), ('duplicate', 'refreshed'))
        self.assertIn(self.spec['title'], self.home.read_text())

    def test_new_source_version_requires_new_review_without_changing_answers(self):
        self.register()
        refresh = progress['refresh']
        previous = refresh(self.root, False, watch=watch)['projects']['demo']['stamp']
        refresh(self.root, True, watch=watch, review=('demo', previous))
        reviewed = refresh(self.root, True, watch=watch)
        self.assertFalse(reviewed['projects']['demo']['issues'])
        page = self.page.read_bytes()
        source = Path(self.spec['evidence'][0])
        source.write_bytes(source.read_bytes() + b'\n')
        new = refresh(self.root, True, watch=watch)
        self.assertNotEqual(new['projects']['demo']['stamp'], previous)
        self.assertTrue(new['projects']['demo']['issues'])
        self.assertIn('demo', new['new_candidates'])
        self.assertEqual(self.page.read_bytes(), page)
        self.assertNotIn('demo', refresh(self.root, True, watch=watch)['new_candidates'])
        with self.assertRaises(ValueError):
            refresh(self.root, True, watch=watch, review=('demo', previous))

    def test_unverified_owner_only_queues_one_safe_candidate(self):
        spec = dict(self.spec, maintenance_owner='different-controller')
        first = self.register(spec)
        self.assertEqual((first['result'], first['reason']), ('candidate', 'owner_unverified'))
        self.assertTrue(first['created'])
        self.assertFalse(self.register(spec)['created'])
        item = json.loads(Path(first['queue_item']).read_text())
        self.assertEqual(item['research_decision'], 'not_evaluated')
        self.assertNotIn(self.spec['controller_receipt'], json.dumps(item, ensure_ascii=False))
        self.assertEqual(self.projects(), {})
        self.assertFalse(self.page.exists())
        self.assertFalse(self.ledger().exists())

    def test_identity_and_root_conflicts_preserve_registered_project(self):
        self.register()
        original = (self.cfg.read_bytes(), self.page.read_bytes())
        for updates in (dict(title='不同项目'), dict(key='other'), dict(key='demo-id')):
            with self.subTest(updates=updates):
                result = self.register(dict(self.spec, **updates))
                self.assertEqual((result['result'], result['reason']), ('candidate', 'registration_conflict'))
                self.assertEqual((self.cfg.read_bytes(), self.page.read_bytes()), original)
        self.assertFalse(self.page.with_name('other.md').exists())

    def test_spec_format_rejected_before_any_publication(self):
        bad_answers = dict(self.spec['answers'])
        bad_answers.pop('还缺')
        for changes in (dict(key='all'), dict(id='../other'), dict(key='x/y'),
                        dict(checked_at='2026-01-01T05:00:00'), dict(source_as_of='9999-01-01'),
                        dict(answers=bad_answers), dict(title='假标题\n## 标题'),
                        dict(title='[[embedded]]'), dict(evidence=[]), dict(roots=[])):
            with self.subTest(changes=changes):
                with self.assertRaises((watch.WatchError, ValueError)):
                    self.register(dict(self.spec, **changes))
        self.assertEqual(self.projects(), {})
        self.assertFalse(self.page.exists())
        self.assertFalse(self.candidate_files())

    def test_unsafe_evidence_is_rejected_even_when_receipt_is_valid(self):
        base = Path(self.spec['roots'][0])
        paths = []
        for name, contents in [('micro.dta', b'data'), ('micro.sav', b'data'), ('micro.rds', b'data'),
                               ('micro.dta.md', b'data'), ('zero.txt', b''), ('bad.txt', b'bad\x00data'),
                               ('raw/nested/summary.md', b'data'), ('form.md', b'person_id: 1'),
                               ('detail.json', b'{"records":[{"person_id":1}]}'),
                               ('large.txt', b'x' * 4_000_001)]:
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
            paths.append(path)
        source = base / 'valid-summary.md'
        source.write_text('汇总表\n')
        (base / 'link.md').symlink_to(source)
        os.link(source, base / 'hard.md')
        paths.extend([base / 'link.md', base / 'hard.md', base / '..' / base.name / 'valid-summary.md',
                      self.home, Path('relative.md')])
        for p in paths:
            with self.subTest(path=p):
                spec = dict(self.spec, evidence=[*self.spec['evidence'], str(p)])
                with self.assertRaises(watch.WatchError):
                    self.register(spec)
        self.assertEqual(self.projects(), {})
        self.assertFalse(self.page.exists())
        self.assertFalse(self.candidate_files())

    def test_each_root_needs_an_evidence_file_and_an_authorized_parent(self):
        sibling = Path(self.spec['roots'][0]).with_name('second-project')
        sibling.mkdir(exist_ok=False)
        for root in (sibling, self.root, sibling / '..' / sibling.name):
            with self.subTest(root=root):
                with self.assertRaises(watch.WatchError):
                    self.register(dict(self.spec, roots=[*self.spec['roots'], str(root)]))
        self.assertEqual(self.projects(), {})
        self.assertFalse(self.page.exists())

class IntakeTests(DepositCase):
    def test_unregistered_preview_receipt_status_and_claim(self):
        args = ['enqueue', '--evidence', str(self.report), '--source', 'verification', '--project', 'demo-id']
        code, preview = self.cli(*args)
        self.assertEqual((code, preview['result']), (0, 'preview'))
        self.assertFalse(self.inbox.exists())
        code, new = self.cli(*args, '--write')
        self.assertEqual((code, new['result'], new['status']), (0, 'queued', 'unregistered_pending'))
        self.assertEqual(watch.refresh_progress('demo-id')['status'], 'unregistered_pending')
        self.assertNotIn('demo-id',self.home.read_text())
        self.assertEqual(self.cli(*args, '--write')[1]['result'], 'duplicate')
        prior = self.root / 'prior.md'
        prior.write_text('existing')
        self.cfg.write_text(json.dumps({'prior': dict(id='old', watch=[prior.name], title='prior')}))
        progress['scheduled_refresh'](self.root)
        self.assertIn('demo-id',self.home.read_text())
        self.assertIn('待认领',self.home.read_text())
        self.publish()
        self.assertNotIn('待认领',self.home.read_text())
        self.assertIn('**还缺**', self.home.read_text())
        self.assertTrue(self.home.read_text().endswith('保留尾部'))
        self.assertIn('与首页一致',progress['current_status'](self.root,'demo-id'))

    def test_claiming_a_pending_id_does_not_duplicate_it_under_its_key(self):
        args = ['enqueue', '--evidence', str(self.report), '--source', 'original', '--write', '--project']
        item = self.cli(*args, 'demo-id')[1]
        self.assertEqual(self.cli(*args, 'demo-id')[1]['status'], 'unregistered_pending')
        self.publish()
        retry = self.cli(*args, 'demo')[1]
        self.assertEqual((retry['result'], retry['queue_item']), ('duplicate', item['queue_item']))
        self.assertEqual(retry['record']['project'], 'demo')

    def test_no_microdata_or_symlink_evidence_in_intake(self):
        link = self.work / 'pointer.md'
        link.symlink_to(self.report)
        for name in ('case.dta', 'case.SAV', 'case.Rds', 'case.dat', 'case.dta.md'):
            (self.work / name).write_text('example')
        for p in [link, self.work / '..' / self.work.name / self.report.name, *self.work.glob('case.*')]:
            with self.subTest(path=p), self.assertRaises(watch.WatchError):
                watch.enqueue(self.inbox, project='demo', source='review', evidence=[p],
                              status='candidate', write=True)
        self.assertFalse(self.inbox.exists())

    def test_individual_columns_escaped_or_tabular_are_rejected(self):
        for text in ['| person_id | value |', 'a\tparticipant_id\tvalue']:
            self.report.write_text(text)
            with self.assertRaises(watch.WatchError):
                self.publish()
        self.report.write_text('ok')
        for text in [r'{"person\u005fid": 1}', '[{"a": 1}]']:
            self.receipt.write_text(text)
            with self.assertRaises(watch.WatchError):
                self.publish()
        self.assertFalse(self.inbox.exists())

    def test_first_addition_to_empty_discovery_baseline_counts(self):
        self.publish()
        second = self.parent / 'New'
        second.mkdir()
        (second / 'HANDOFF.md').write_text('first delivery')
        self.assertEqual(progress['scheduled_refresh'](self.root)['discovery']['changed'], 1)
        self.assertEqual(progress['scheduled_refresh'](self.root)['discovery']['changed'], 0)

    def test_internal_symlink_to_page_folder_does_not_publish(self):
        self.page.parent.parent.mkdir(parents=True)
        self.page.parent.symlink_to(self.root / 'config', target_is_directory=True)
        with self.assertRaises(watch.WatchError):
            self.publish()
        self.assertFalse((self.root / 'config/demo.md').exists())
        self.assertEqual(self.cfg.read_text(), '{}')

    def test_formal_receipt_must_cover_all_claimed_roots(self):
        other = self.parent / 'sibling'
        other.mkdir()
        proof = other / 'HANDOFF.md'
        proof.write_text('external delivery')
        self.spec['roots'].append(str(other))
        self.spec['evidence'].append(str(proof))
        self.assertEqual(self.publish()['reason'], 'owner_unverified')
        self.assertFalse(self.page.exists())
        self.receipt.write_text(json.dumps(dict(json.loads(self.receipt.read_bytes()), roots=self.spec['roots'])))
        self.assertEqual(self.publish()['result'], 'registered')
        self.assertNotIn('待认领', self.home.read_text())

    def test_directory_candidates_never_crowd_out_pending_receipts(self):
        self.publish()
        for i in range(23):
            folder = self.parent / f'AAA{i}'
            folder.mkdir()
            (folder / 'HANDOFF.md').write_text('new')
        self.cli('enqueue', '--project', 'zzz', '--source', 'test', '--evidence', str(self.report), '--write')
        scan = progress['scheduled_refresh'](self.root)['discovery']
        self.assertEqual((scan['unclaimed'], scan['discovered']), (1, 23))
        page = self.home.read_text()
        self.assertLess(page.index('zzz'), page.index('目录发现'))
        self.assertIn('discover-projects', page)

    def test_prior_maintenance_receipts_only_hide_exact_consumed_item(self):
        self.publish()
        args = ['enqueue', '--evidence', str(self.report), '--source', 'lookup', '--write', '--project']
        item = Path(self.cli(*args, 'legacy')[1]['queue_item'])
        resolution = self.inbox / 'resolutions/first.json'
        resolution.parent.mkdir()
        row = dict(queue_item=str(item), queue_sha256=watch.sha(item.read_bytes()), consumer='controller',
                   result='verified_maintenance_delta', consumed_at='2026-12-17T03:15:00+08:00')
        resolution.write_text(json.dumps(row))
        self.assertEqual(progress['scheduled_refresh'](self.root)['discovery']['unclaimed'], 0)
        resolution.write_text(json.dumps(dict(row, queue_sha256='0'*64)))
        scan = progress['scheduled_refresh'](self.root)['discovery']
        self.assertEqual(scan['unclaimed'], 1)
        self.assertIn('收件处置回执待核', scan['errors'])
        self.assertIn('legacy', self.home.read_text())

    def test_alias_and_key_share_a_single_canonical_receipt(self):
        self.publish()
        args = ['enqueue', '--evidence', str(self.report), '--source', 'release', '--write', '--project']
        a = self.cli(*args,'demo-id')[1]
        b = self.cli(*args,'demo')[1]
        self.assertEqual((a['status'], a['result'], b['result']), ('refreshed','queued','duplicate'))
        self.assertEqual(a['queue_item'], b['queue_item'])
        self.assertEqual(a['record']['project'], 'demo')
        self.report.write_text('corrected data')
        self.assertEqual(self.cli(*args,'demo')[1]['result'], 'queued')

    def test_registration_cli_readonly_and_scheduled_navigation_retry(self):
        spec_file = self.work / 'registration.json'
        spec_file.write_text(json.dumps(self.spec))
        args = ['register-project', '--spec', str(spec_file)]
        self.assertEqual(self.cli(*args)[1]['result'],'preview')
        self.assertFalse(self.inbox.exists())
        self.nav.write_text('unrelated content')
        code,out = self.cli(*args, '--write')
        self.assertEqual((code,out['result'],out['status']),(1,'registered','refresh_failed'))
        self.assertEqual(self.nav.read_text(),'unrelated content')
        self.nav.write_text('## 项目与研究共识\n')
        progress['scheduled_refresh'](self.root)
        self.assertIn('wiki/status/projects/demo|', self.nav.read_text())
        self.assertFalse(progress['scheduled_refresh'](self.root)['homepage_changed'])

    def test_missing_owner_or_wrong_receipt_root_remains_candidate(self):
        spec = self.spec.copy()
        spec.pop('controller_receipt')
        self.assertEqual(watch.register_project(spec,write=True)['result'], 'candidate')
        old = json.loads(self.receipt.read_text())
        for delta in [dict(controller='other'),dict(root='/'),dict(project_id='different'),dict(formal_delivery=False)]:
            self.receipt.write_text(json.dumps(dict(old,**delta)))
            self.assertEqual(self.publish()['result'], 'candidate')
        self.assertFalse(self.page.exists())
        self.assertEqual(self.cfg.read_text(),'{}')

    def test_versioned_dual_d8_snapshot_locators_are_not_interchangeable(self):
        sources=[]
        for day,lesson in [('20261214','两波四类无约束 MS-LTA 欠识别'),('20261217','SAVEDATA 列名冲突')]:
            path=self.work/('LESSONS_LEARNED_'+day+'.md')
            path.write_text('# Topic\n'*19+'D8 '+lesson+'\n')
            sources.append(source_registry.SourceSpec('lessons/'+day, path, 'audit'))
        manifest=source_registry.publish_batch(sources,vault=self.root,write=True)['manifest']
        entries=[v['versions'][0] for v in manifest['sources'].values()]
        tags={(r['source_id'],r['version'],'lines:20-20') for r in entries}
        self.assertEqual(len(tags),2)
        for i, entry in enumerate(entries):
            kwargs=dict(vault=self.root,manifest=manifest,source_id=entry['source_id'],
                        version=entry['version'],locator='lines:20-20')
            self.assertTrue(source_registry.validate_evidence(entry['snapshot_path'],**kwargs)['ok'])
            self.assertFalse(source_registry.validate_evidence(entries[1-i]['snapshot_path'],**kwargs)['ok'])

    def test_registration_quote_checker_and_yaml(self):
        self.publish()
        fm,_=wiki_checks.frontmatter(self.page.read_text())
        self.assertEqual(fm['type'],'status')
        validate=runpy.run_path(str(TOOLS/'quote-check.py'))['validate_page']
        errors,n=validate(self.page,self.root)
        self.assertEqual((errors,n),([],1))

    def test_cli_entry_uses_real_file_imports(self):
        import shutil
        (self.root/'tools').mkdir()
        for name in ('research-watch.py','research-progress.py','source_registry.py'):
            shutil.copy(TOOLS/name,self.root/'tools'/name)
        spec=self.work/'register.json'
        spec.write_text(json.dumps(self.spec))
        r=subprocess.run([sys.executable,'-B',str(self.root/'tools/research-watch.py'),
                          'register-project','--spec',str(spec),'--write'],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(json.loads(r.stdout)['status'],'refreshed')

class DiscoveryTests(DepositCase):
    def test_read_only_discovery_two_depths_escape_exclusions_and_symlinks(self):
        unsafe = self.parent/'[title](unsafe)<tag>'
        artifacts=unsafe/'06_reports'
        artifacts.mkdir(parents=True)
        (artifacts/'LESSONS_LEARNED_2026.md').write_text('contents should never be read')
        (unsafe/'THREE_WAY_CONSENSUS_2.md').write_text('signed')
        for name in ('raw','archives','data','05_output','归档','old/dir/deeper'):
            p=self.parent/name
            p.mkdir(parents=True)
            (p/'HANDOFF.md').write_text('ignored')
        (self.parent/'linked').symlink_to(self.work,target_is_directory=True)
        other=self.parent/'other'
        other.mkdir()
        (other/'HANDOFF.md').symlink_to(self.report)
        (other/'nest').symlink_to(self.work,target_is_directory=True)
        saved=self.cfg.read_bytes()
        code,results=self.cli('discover-projects')
        self.assertEqual(code,0)
        self.assertEqual({r['root'] for r in results['candidates']},{str(self.work),str(unsafe)})
        self.assertEqual(sorted(x['files'] for x in results['candidates']),[1,2])
        self.assertFalse(self.inbox.exists())
        self.publish()
        self.assertNotIn('<tag>',self.home.read_text())
        self.assertNotIn('[title]',self.home.read_text())
        self.assertNotIn('contents should never',self.home.read_text())
        self.assertIn('待认领',self.home.read_text())
        self.assertIn('与首页一致',progress['current_status'](self.root,'demo'))
        self.assertNotEqual(self.cfg.read_bytes(),saved)
        self.assertEqual(len(watch.discover_projects(self.root)['candidates']),1)

    def test_first_baseline_then_unchanged_then_metadata_change(self):
        second=self.parent/'Next'
        second.mkdir()
        new=second/'HANDOFF.md'
        new.write_text('v1')
        self.publish()
        state=self.inbox/'project-discovery.json'
        self.assertEqual(set(json.loads(state.read_bytes())),{str(second)})
        before=state.stat().st_mtime_ns
        first=progress['scheduled_refresh'](self.root)
        self.assertEqual(first['discovery']['changed'],0)
        self.assertFalse(first['homepage_changed'])
        self.assertEqual(before,state.stat().st_mtime_ns)
        new.write_text('changed')
        self.assertEqual(progress['scheduled_refresh'](self.root)['discovery']['changed'],1)
        self.assertEqual(progress['scheduled_refresh'](self.root)['discovery']['changed'],0)
        self.assertEqual(self.home.read_text().count('Next'),1)

    def test_scan_budget_and_missing_directory_are_explicit(self):
        with mock.patch.object(watch,'DISCOVERY_LIMIT',1):
            result=watch.discover_projects(self.root)
        self.assertEqual(result['examined'],1)
        self.assertTrue(result['errors'])
        self.policy.write_text(json.dumps(dict(parents=[str(self.parent/'missing')])))
        self.assertTrue(watch.discover_projects(self.root)['errors'])

    def test_traversal_policy_and_external_symlink_do_not_expand_scope(self):
        link=self.root/'link'
        link.symlink_to(self.parent,target_is_directory=True)
        for path in (self.parent/'..'/'research',link):
            self.policy.write_text(json.dumps(dict(parents=[str(path)])))
            result=watch.discover_projects(self.root)
            self.assertTrue(result['errors'])
            self.assertFalse(result['candidates'])
            with self.assertRaises(watch.WatchError):
                self.publish()
            self.assertFalse(self.page.exists())

    def test_malformed_inbox_does_not_hide_other_projects(self):
        self.publish()
        bad=self.inbox/'items'/('c'*64+'.json')
        bad.write_text('{wrong')
        result=progress['scheduled_refresh'](self.root)
        self.assertTrue(result['discovery']['errors'])
        self.assertIn('演示项目',self.home.read_text())
        self.assertIn('扫描异常',self.home.read_text())
        self.assertEqual(bad.read_text(),'{wrong')
