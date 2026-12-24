"""09 discovery, registration and recovery in isolated, disposable vaults."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import threading
from unittest import mock

if __package__:
    from . import test_auto_deposit_consensus as fixtures
else:
    import test_auto_deposit_consensus as fixtures

watch = fixtures.watch
progress = fixtures.progress


class CrossdomainCase(fixtures.DepositCase):
    def setUp(self):
        super().setUp()
        self.report.unlink()  # Each scan has an explicit inventory.
        self.receipt.unlink()

    @staticmethod
    def put(path, text='Summary'):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def configure(self, *parents, shared=(), **limits):
        self.policy.write_text(json.dumps(dict(parents=list(map(str, parents)),
                                               shared_parents=list(map(str, shared)), **limits)))

    def shared(self, key, report, *, pid=None, patterns=(), root=None):
        root = root or report.parent
        owner = 'fixture:' + key
        pid = pid or key + '-id'
        receipt = root / ('CLOSEOUT_' + key + '.json')
        claim = dict(scope='shared', root=str(root), controller=owner, task='task-' + key,
                     formal_delivery=True, project_id=pid, evidence=[str(report)])
        spec = dict(self.spec, scope='shared', key=key, id=pid, title='Project ' + key,
                    maintenance_owner=owner, roots=[str(root)], controller_receipt=str(receipt),
                    evidence=[str(report), str(receipt)])
        if patterns:
            spec['watch_patterns'] = claim['watch_patterns'] = list(map(str, patterns))
        self.put(receipt, json.dumps(claim))
        return spec

    def register(self, spec):
        return watch.register_project(spec, write=True)

    def projects(self):
        return json.loads(self.cfg.read_bytes())

    def scan(self, projects=None):
        result = watch.discover_projects(self.root, projects)
        self.assertEqual(result['errors'], [])
        return result['candidates']

    def counts(self, projects=None):
        return [(Path(row['root']).name, row['files']) for row in self.scan(projects)]

    def refresh(self):
        return progress['refresh'](self.root, True, watch=watch)


class Discovery09Tests(CrossdomainCase):
    def test_r1_root_only_watch_a_only_separate_control(self):
        parent = self.parent.with_name('work')
        top = self.put(parent / 'HANDOFF_industry.md')
        self.configure(parent)
        self.assertEqual(self.counts({}), [('work', 1)])
        row, = self.scan({})
        self.assertEqual((row['scope'], row['kind']), ('shared', 'parent_top_level'))
        self.assertIn(top.name, row['sample_files'])
        a = self.put(parent / 'shared/HANDOFF_paper.md')
        b = self.put(a.with_name('HANDOFF_ppt.md'))
        self.assertCountEqual(self.counts({}), [('work', 1), ('shared', 2)])
        legacy = dict(paper=dict(id='paper', watch=[str(a)]))
        self.assertCountEqual(self.counts(legacy), [('work', 1), ('shared', 1)])
        # Isolate each R1 probe by covering the earlier positive controls.
        legacy['industry'] = dict(id='industry', watch=[str(top)])
        self.assertEqual(self.counts(legacy), [('shared', 1)])
        self.put(parent / 'separate/HANDOFF_other.md')
        self.assertCountEqual(self.counts(legacy), [('separate', 1), ('shared', 1)])
        legacy['ppt'] = dict(id='ppt', watch=[str(b)])
        self.assertEqual(self.counts(legacy), [('separate', 1)])
        self.assertFalse(self.inbox.exists())

    def test_date_prefixes_and_separators_with_case_insensitive_markdown(self):
        names = ['20261218_HANDOFF.md', '2026-12-18-lessons_learned_v1.MD',
                 '2026_12_18_THREE_WAY_CONSENSUS draft.md', 'handoff.final.md']
        for name in names + ['HANDOFFISH.md', '19991231_HANDOFF.md', '20261218HANDOFF.md',
                             '20261218_HANDOFF.txt', 'notes_HANDOFF.md', 'HANDOFF.md.bak',
                             'HANDOFF.md.lock', 'HANDOFF.bak.md', 'HANDOFF.lock.md']:
            self.put(self.parent / name)
        row, = self.scan()
        self.assertEqual((row['root'], row['files']), (str(self.parent), len(names)))
        self.assertTrue(set(row['sample_files']) <= set(names))

    def test_metadata_only_and_sanitized_samples(self):
        proof = self.put(self.parent / 'HANDOFF_<tag>[link].md', 'NEVER_READ_THIS_BODY')
        original = Path.open

        def check_open(path, *args, **kwargs):
            self.assertNotEqual(path, proof, 'discovery opened a source file')
            return original(path, *args, **kwargs)

        with mock.patch.object(Path, 'open', check_open):
            row, = self.scan()
        self.assertEqual(row['files'], 1)
        self.assertTrue(row['sample_files'])
        sample = json.dumps(row['sample_files'])
        for hidden in ('<tag>', '[link]', str(self.parent), 'NEVER_READ_THIS_BODY'):
            self.assertNotIn(hidden, sample)

    def test_links_exclusions_microdata_and_oversize_at_both_levels(self):
        for folder in (self.parent, self.work):
            source = self.put(folder / 'HANDOFF_original.md')
            os.link(source, folder / 'HANDOFF_copy.md')
            (folder / 'HANDOFF_link.md').symlink_to(source)
            self.put(folder / 'HANDOFF_zero.md', '')
            with (folder / 'HANDOFF_large.md').open('wb') as stream:
                stream.truncate(4_000_001)
            for name in ('HANDOFF_dta.md', 'HANDOFF_respondents.md', 'HANDOFF_microdata.md',
                         'raw/HANDOFF.md', 'data/HANDOFF.md', '归档/HANDOFF.md'):
                self.put(folder / name)
        self.assertEqual(self.scan(), [])

    def assert_blocked_intake(self, path):
        spec = self.shared('demo', path)
        with self.assertRaises(watch.WatchError):
            self.register(spec)
        with self.assertRaises(watch.WatchError):
            watch.enqueue(self.inbox, project='demo', source='fixture', evidence=[path],
                          status='candidate', write=True)
        self.assertEqual(self.projects(), {})
        self.assertFalse(self.page.exists())
        self.assertFalse(any((self.inbox / 'items').glob('*.json')))

    def test_credential_filenames_excluded_from_discovery_registration_and_queue(self):
        for name in ('.env', 'HANDOFF_secret.md', 'HANDOFF_API_TOKEN.md', 'HANDOFF_Credentials.md',
                     'HANDOFF_passwords.md', 'HANDOFF_id_rsa.md', 'HANDOFF_.env.md'):
            with self.subTest(name=name):
                self.assert_blocked_intake(self.put(self.work / name))
        self.assertEqual(self.scan(), [])

    def test_private_key_headers_and_case_fields_rejected_before_publication(self):
        for body in ('-----BEGIN PRIVATE KEY-----', '# Summary\n-----BEGIN RSA PRIVATE KEY-----',
                     '-----BEGIN OPENSSH PRIVATE KEY-----', '| person_id | value |',
                     'participant_id: 1', '身份证号: 1'):
            with self.subTest(body=body):
                self.assert_blocked_intake(self.put(self.report, body))
        self.assert_blocked_intake(self.put(self.work / 'summary.json', r'{"nested":{"person\u005fid":1}}'))

    def test_traversal_links_and_unlisted_roots_rejected(self):
        outside = self.put(self.parent.with_name('unlisted') / 'HANDOFF.md')
        self.assertEqual(self.scan(), [])
        for path in (outside, self.put(self.work / 'nested/HANDOFF.md'), self.put(self.parent / 'raw/HANDOFF.md')):
            with self.subTest(path=path), self.assertRaises(watch.WatchError):
                self.register(self.shared('demo', path))
        local = self.put(self.report)
        link = self.work / 'HANDOFF_link.md'
        link.symlink_to(outside)
        self.assert_blocked_intake(link)
        self.assert_blocked_intake(self.work / '..' / self.work.name / local.name)
        hard = self.work / 'HANDOFF_hard.md'
        os.link(local, hard)
        self.assert_blocked_intake(hard)


class Ownership09Tests(CrossdomainCase):
    def assert_candidate(self, result, reason='registration_conflict'):
        self.assertEqual((result['result'], result['reason']), ('candidate', reason))
        item = json.loads(Path(result['queue_item']).read_bytes())
        self.assertEqual((item['kind'], item['reason'], item['status']),
                         ('registration_candidate', reason, 'candidate'))
        self.assertEqual(item['research_decision'], 'not_evaluated')
        self.assertEqual(item['project'], result['project'])

    def test_top_level_and_sibling_sources_remain_separate(self):
        other = self.parent.with_name('shared')
        self.configure(self.parent, shared=[other])
        first = self.shared('alpha', self.put(other / 'HANDOFF_alpha.md'))
        second = self.shared('beta', self.put(other / 'HANDOFF_beta.md'))
        self.put(other / 'paper/HANDOFF.md')
        self.assertEqual(self.register(first)['result'], 'registered')
        self.assertCountEqual(self.counts(), [('shared', 1), ('paper', 1)])
        self.assertEqual(self.register(second)['result'], 'registered')
        self.assertEqual(self.counts(), [('paper', 1)])
        for spec in (first, second):
            cfg = self.projects()[spec['key']]
            self.assertEqual(cfg['scope'], 'shared')
            self.assertCountEqual(cfg['watch'], spec['evidence'])
            self.assertEqual(self.register(spec)['result'], 'duplicate')

    def test_historical_watch_does_not_exclude_unrelated_registration(self):
        a = self.put(self.work / 'HANDOFF_a.md')
        b = self.put(self.work / 'HANDOFF_b.md')
        previous = dict(id='legacy', title='Legacy', watch=[str(a)])
        self.cfg.write_text(json.dumps(dict(legacy=previous)))
        self.assertEqual(self.register(self.shared('beta', b))['result'], 'registered')
        self.assert_candidate(self.register(self.shared('alpha', a)))
        self.assertEqual(self.projects()['legacy'], previous)
        self.assertEqual(self.scan(), [])

    def test_exact_and_pattern_coverage_and_conflicts(self):
        a = self.put(self.work / 'HANDOFF_ppt.md')
        pattern = self.work / 'HANDOFF_ppt*.md'
        self.assertEqual(self.register(self.shared('alpha', a, patterns=[pattern]))['result'], 'registered')
        self.assertEqual(self.projects()['alpha']['watch_patterns'], [str(pattern)])
        update = self.put(self.work / 'HANDOFF_ppt_v2.md')
        b = self.put(self.work / 'HANDOFF_paper.md')
        self.assertEqual(self.counts(), [(self.work.name, 1)])
        self.assert_candidate(self.register(self.shared('overlap', update)))
        self.assert_candidate(self.register(self.shared('overlap2', b, patterns=[pattern])))
        self.assertEqual(self.register(self.shared('beta', b))['result'], 'registered')
        self.assertEqual(self.scan(), [])

    def test_receipt_must_authorize_scope_evidence_and_pattern(self):
        report = self.put(self.work / 'HANDOFF_ppt.md')
        spec = self.shared('demo', report, patterns=[self.work / 'HANDOFF_ppt*.md'])
        receipt = Path(spec['controller_receipt'])
        valid = json.loads(receipt.read_text())
        for field, value in [('scope', 'exclusive'), ('root', str(self.parent)),
                             ('evidence', [str(self.work / 'other.md')]), ('watch_patterns', []),
                             ('controller', 'different-owner')]:
            with self.subTest(field=field):
                self.put(receipt, json.dumps({**valid, field: value}))
                self.assert_candidate(self.register(spec), 'owner_unverified')
                self.assertEqual(self.projects(), {})
                self.assertFalse(self.page.exists())
        self.put(receipt, json.dumps(valid))
        self.assertEqual(self.register(spec)['result'], 'registered')
        self.assertEqual(self.refresh()['discovery']['unclaimed'], 0)

    def test_patterns_cannot_expand_scope_or_claim_an_entire_folder(self):
        proof = self.put(self.report)
        for pattern in ('*.md', 'HANDOFF_**.md', '../HANDOFF_a*.md', 'nested/HANDOFF_a*.md',
                        'HANDOFF_[ab]*.md', 'HANDOFF_token*.md'):
            with self.subTest(pattern=pattern), self.assertRaises(watch.WatchError):
                self.register(self.shared('demo', proof, patterns=[self.work / pattern]))
        self.assertEqual(self.projects(), {})

    def test_shared_blocks_an_exclusive_claim_to_the_same_folder(self):
        shared = self.shared('alpha', self.put(self.work / 'HANDOFF_alpha.md'))
        self.assertEqual(self.register(shared)['result'], 'registered')
        self.assert_candidate(self.register(self.exclusive()))
        self.assertEqual(set(self.projects()), {'alpha'})
        self.assertEqual(self.counts(), [(self.work.name, 1)])

    def exclusive(self):
        self.put(self.report)
        self.put(self.receipt, json.dumps(dict(controller=self.spec['maintenance_owner'], task='abc',
                                             project_id='demo-id', root=str(self.work), formal_delivery=True)))
        return dict(self.spec, scope='exclusive')

    def test_exclusive_blocks_shared_and_is_skipped_in_discovery(self):
        self.assertEqual(self.register(self.exclusive())['result'], 'registered')
        shared = self.shared('alpha', self.put(self.work / 'HANDOFF_alpha.md'))
        self.assert_candidate(self.register(shared))
        self.assertEqual(set(self.projects()), {'demo'})
        self.assertEqual(self.scan(), [])

    def race(self, first, second):
        gate = threading.Barrier(2, timeout=10)

        def claim(spec):
            gate.wait()
            return self.register(spec)

        # Keep publication and the inbox lock real. Refresh once after both claims.
        with mock.patch.object(watch, 'refresh_progress', return_value={}):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(claim, spec) for spec in (first, second)]
                results = [f.result(timeout=20) for f in futures]
        self.refresh()
        registered = {r['project'] for r in results if r['result'] == 'registered'}
        self.assertEqual(set(self.projects()), registered)
        self.assertEqual({p.stem for p in self.page.parent.glob('*.md')}, registered)
        self.assertEqual({p.stem for p in (self.inbox / 'registrations').glob('*.json')}, registered)
        return results

    def test_concurrent_disjoint_files_publish_both_pages(self):
        first = self.shared('alpha', self.put(self.work / 'HANDOFF_alpha.md'))
        second = self.shared('beta', self.put(self.work / 'HANDOFF_beta.md'))
        results = self.race(first, second)
        self.assertEqual([r['result'] for r in results], ['registered', 'registered'])
        self.assertEqual(self.scan(), [])

    def check_race_conflict(self, first, second):
        results = self.race(first, second)
        self.assertCountEqual([r['result'] for r in results], ['registered', 'candidate'])
        lost, = [r for r in results if r['result'] == 'candidate']
        self.assert_candidate(lost)
        spec, = [s for s in (first, second) if s['key'] == lost['project']]
        retry = self.register(spec)
        self.assert_candidate(retry)
        self.assertFalse(retry['created'])
        self.assertEqual(retry['queue_item'], lost['queue_item'])
        self.assertEqual(len(list(self.page.parent.glob('*.md'))), 1)

    def test_concurrent_same_evidence_one_page_one_conflict(self):
        report = self.put(self.report)
        self.check_race_conflict(self.shared('alpha', report), self.shared('beta', report))

    def test_concurrent_same_project_id_one_page_one_conflict(self):
        first = self.shared('alpha', self.put(self.work / 'HANDOFF_alpha.md'), pid='common')
        second = self.shared('beta', self.put(self.work / 'HANDOFF_beta.md'), pid='common')
        self.check_race_conflict(first, second)
        self.assertEqual(self.counts(), [(self.work.name, 1)])


class Coverage09Tests(CrossdomainCase):
    def test_independent_quotas_and_shallow_first_before_deep_files(self):
        # Five entries through depth one. A depth-first walk of test-project
        # would consume the allowance inside reports before z-later or the top file.
        for i in range(12):
            self.put(self.work / 'reports' / f'HANDOFF_{i}.md')
        later = self.put(self.parent / 'z-later/HANDOFF.md').parent
        self.put(self.parent / 'HANDOFF_top.md')
        second = self.parent.with_name('second')
        self.put(second / 'HANDOFF.md')
        other = self.put(second / 'sibling/HANDOFF.md').parent
        self.configure(self.parent, shared=[second], per_parent_limit=4,
                       parent_limits={str(self.parent): 5})
        original = os.scandir

        @contextmanager
        def ordered(path):
            # Force the large subtree first independently of filesystem order.
            with original(path) as entries:
                rows = sorted(entries, key=lambda e: (e.name != self.work.name, e.name))
            yield iter(rows)

        with mock.patch.object(watch.os, 'scandir', ordered):
            scan = watch.discover_projects(self.root)
        self.assertCountEqual([r['root'] for r in scan['candidates']],
                              list(map(str, [self.parent, later, second, other])))
        status = {r['parent']: r for r in scan['by_parent']}
        self.assertEqual(set(status), {str(self.parent), str(second)})
        keys = {'parent', 'label', 'mode', 'examined', 'limit', 'truncated', 'candidates',
                'top_level_files', 'errors', 'uncovered_note'}
        for row in status.values():
            self.assertTrue(keys <= row.keys())
            self.assertEqual((row['top_level_files'], row['candidates']), (1, 2))
        full, small = status[str(self.parent)], status[str(second)]
        self.assertEqual((full['examined'], full['limit'], full['truncated']), (5, 5, True))
        self.assertTrue(full['uncovered_note'])
        self.assertEqual((small['examined'], small['limit'], small['truncated']), (3, 4, False))
        self.assertEqual(small['errors'], [])
        self.assertEqual(scan['examined'], 8)
        self.assertEqual(scan['errors'], full['errors'])
        self.assertTrue(any('扫描已达上限' in msg and self.parent.name in msg for msg in full['errors']))
        self.assertFalse(self.inbox.exists())
        self.configure(self.parent, shared=[second])
        self.assertCountEqual(self.counts(), [(self.parent.name, 1), (later.name, 1),
                                             (self.work.name, 12), (second.name, 1), (other.name, 1)])

    def test_single_parent_limit_still_uses_module_default(self):
        self.put(self.report)
        with mock.patch.object(watch, 'DISCOVERY_LIMIT', 1):
            scan = watch.discover_projects(self.root)
        row, = scan['by_parent']
        self.assertEqual((scan['examined'], row['examined'], row['limit']), (1, 1, 1))
        self.assertTrue(row['truncated'])
        self.assertTrue(scan['errors'])

    def status(self):
        return json.loads((self.inbox / 'discovery-status.json').read_bytes())

    def start_tracking(self):
        self.put(self.parent / 'HANDOFF_unclaimed.md')
        result = self.register(self.shared('demo', self.put(self.report)))
        self.assertEqual((result['result'], result['status']), ('registered', 'refreshed'))
        self.assertFalse(self.refresh()['homepage_changed'])
        return self.inbox / 'project-discovery.json'

    def test_status_separate_from_flat_baseline_and_stable_homepage(self):
        baseline = self.start_tracking()
        row, = self.scan()
        self.assertEqual(json.loads(baseline.read_bytes()), {row['root']: row['digest']})
        state = self.status()
        self.assertTrue(state['checked_at'])
        self.assertTrue(state['last_success'])
        parent, = state['by_parent']
        self.assertEqual(parent['parent'], str(self.parent))
        home = self.home.read_bytes()
        self.assertIn('> [!info]-', home.decode())
        self.assertIn(parent['label'], home.decode())
        self.assertNotIn(state['checked_at'], home.decode())
        self.assertFalse(self.refresh()['homepage_changed'])
        self.assertEqual(self.home.read_bytes(), home)
        self.put(self.parent / 'HANDOFF_updated.md')
        self.assertEqual(self.refresh()['discovery']['changed'], 1)
        self.assertEqual(self.refresh()['discovery']['changed'], 0)

    def test_failed_scan_preserves_last_success_and_baseline_then_recovers(self):
        baseline = self.start_tracking()
        previous = baseline.read_bytes()
        success = self.status()['last_success']
        self.put(self.parent / 'HANDOFF_new.md')
        original = os.scandir

        def denied(path):
            if path == self.parent or path == str(self.parent):
                raise PermissionError('fixture access denied')
            return original(path)

        with mock.patch.object(watch.os, 'scandir', denied):
            errors = self.refresh()['discovery']['errors']
        self.assertTrue(any('不可读' in msg or '权限' in msg for msg in errors), errors)
        self.assertEqual(self.status()['last_success'], success)
        self.assertEqual(baseline.read_bytes(), previous)
        self.assertIn('扫描异常', self.home.read_text())
        with mock.patch.object(watch, 'DISCOVERY_LIMIT', 1):
            self.assertTrue(self.refresh()['discovery']['errors'])
        self.assertTrue(self.status()['by_parent'][0]['truncated'])
        self.assertEqual(self.status()['last_success'], success)
        self.assertEqual(baseline.read_bytes(), previous)
        clean = self.refresh()['discovery']
        self.assertEqual((clean['errors'], clean['changed']), ([], 1))
        self.assertFalse(self.status()['by_parent'][0]['truncated'])
        self.assertNotIn('扫描异常', self.home.read_text())
        self.assertFalse(self.refresh()['homepage_changed'])

    def test_missing_parent_does_not_mask_other_projects(self):
        self.start_tracking()
        missing = self.parent.with_name('absent')
        self.configure(self.parent, shared=[missing])
        partial = self.refresh()['discovery']
        self.assertEqual(partial['discovered'], 1)
        self.assertTrue(partial['errors'])
        status = {r['parent']: r for r in self.status()['by_parent']}
        self.assertFalse(status[str(self.parent)]['errors'])
        self.assertTrue(status[str(missing)]['errors'])
        self.assertFalse(status[str(missing)]['truncated'])
        self.put(missing / 'HANDOFF.md')
        clean = self.refresh()['discovery']
        self.assertEqual((clean['errors'], clean['discovered']), ([], 2))
        self.assertIn(missing.name, self.home.read_text())
        self.assertFalse(self.refresh()['homepage_changed'])

    def test_bad_queue_item_kept_visible_then_clean_scan_clears_error(self):
        self.start_tracking()
        bad = self.put(self.inbox / 'items' / ('a' * 64 + '.json'), '{invalid')
        failed = self.refresh()['discovery']
        self.assertTrue(any('收件内容待核' in msg for msg in failed['errors']))
        self.assertEqual(failed['discovered'], 1)
        self.assertEqual(bad.read_text(), '{invalid')
        self.assertIn('Project demo', self.home.read_text())
        self.assertIn('扫描异常', self.home.read_text())
        bad.rename(bad.with_suffix('.invalid'))
        self.assertEqual(self.refresh()['discovery']['errors'], [])
        self.assertNotIn('扫描异常', self.home.read_text())
        self.assertFalse(self.refresh()['homepage_changed'])
