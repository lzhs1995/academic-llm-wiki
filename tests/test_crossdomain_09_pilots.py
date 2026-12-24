"""Three shared-folder cross-domain scenarios plus a research control project, all synthetic."""
import hashlib
import json

if __package__:
    from . import test_auto_deposit_consensus as fixtures
    from . import test_crossdomain_09_consensus as cases
else:
    import test_auto_deposit_consensus as fixtures
    import test_crossdomain_09_consensus as cases

watch = fixtures.watch
progress = fixtures.progress


class CrossdomainScenarioTests(cases.CrossdomainCase):
    def setUp(self):
        super().setUp()
        self.industry = self.parent.with_name('industry-briefs')
        self.writing = self.parent.with_name('shared-writing')
        self.ops = self.parent.with_name('shared-ops')
        for folder in (self.industry, self.writing, self.ops):
            folder.mkdir()
        self.configure(self.industry, self.parent, shared=[self.writing, self.ops])

    def cycle(self, key, title, proof, answer, revision, *, neighbor=None):
        folder = proof.parent
        before, = self.scan()
        self.assertEqual((before['root'], before['kind'], before['files']),
                         (str(folder), 'parent_top_level', 2 if neighbor else 1))
        spec = self.shared(key, proof)
        spec.update(title=title, answers={'能用': answer, '还缺': '修改后仍需复核',
                                         '接下来': '核对下一版交付件', '待决定': '暂无'})
        original_hash = hashlib.sha256(proof.read_bytes()).hexdigest()
        published = self.register(spec)
        self.assertEqual((published['result'], published['status']), ('registered', 'refreshed'))
        self.assertEqual(self.register(spec)['result'], 'duplicate')
        self.assertEqual(set(self.projects()), {key})
        config = self.projects()[key]
        self.assertEqual((config['scope'], config['roots']), ('shared', [str(folder)]))
        self.assertCountEqual(config['watch'], spec['evidence'])
        self.assertEqual(self.nav.read_text(encoding='utf-8').count('wiki/status/projects/' + key + '|'), 1)
        self.assertIn(answer, self.home.read_text(encoding='utf-8'))
        first = self.refresh()['projects'][key]['stamp']
        progress['refresh'](self.root, True, watch=watch, review=(key, first))
        self.assertFalse(self.refresh()['projects'][key]['issues'])
        page = self.page.with_name(key + '.md')
        reviewed = page.read_bytes()
        manifest = json.loads((self.root / 'sources/manifest.json').read_bytes())
        source, = manifest['sources'].values()
        original, = source['versions']
        snapshot = self.root / original['snapshot_path']
        initial = snapshot.read_bytes()
        metadata = json.loads(initial)
        self.assertEqual(metadata['files'][str(proof)], original_hash)
        self.assertEqual(set(metadata['files']), set(spec['evidence']))
        self.assertFalse(progress['scheduled_refresh'](self.root)['homepage_changed'])

        if neighbor:
            left, = self.scan()
            self.assertEqual((left['root'], left['files']), (str(folder), 1))
            self.assertIn(neighbor.name, left['sample_files'])
            self.put(neighbor, 'Different project updated independently')
            independent = progress['scheduled_refresh'](self.root)
            self.assertEqual(independent['discovery']['changed'], 1)
            self.assertEqual(independent['projects'][key]['stamp'], first)
            self.assertFalse(independent['projects'][key]['issues'])
            self.assertEqual(independent['new_candidates'], [])
        else:
            self.assertEqual(self.scan(), [])

        self.put(proof, revision)
        changed = progress['scheduled_refresh'](self.root)
        project = changed['projects'][key]
        self.assertNotEqual(project['stamp'], first)
        self.assertTrue(project['issues'])
        self.assertEqual(changed['new_candidates'], [key])
        self.assertEqual(changed['discovery']['changed'], 0)
        self.assertEqual(page.read_bytes(), reviewed)
        self.assertEqual(snapshot.read_bytes(), initial)
        self.assertIn(answer, self.home.read_text(encoding='utf-8'))
        self.assertNotIn(revision, self.home.read_text(encoding='utf-8'))
        self.assertIn('待核对', self.home.read_text(encoding='utf-8'))
        receipts = [json.loads(p.read_bytes()) for p in (self.inbox / 'items').glob('*.json')]
        checks = {r['version']: r for r in receipts if r.get('kind') == 'progress_review'}
        self.assertEqual(set(checks), {first, project['stamp']})
        self.assertEqual(checks[first]['evidence']['files'][str(proof)], original_hash)
        latest = checks[project['stamp']]
        self.assertEqual(latest['research_decision'], 'not_evaluated')
        self.assertEqual(latest['evidence']['files'][str(proof)], hashlib.sha256(proof.read_bytes()).hexdigest())
        self.assertEqual(set(latest['evidence']['files']), set(spec['evidence']))
        stable = progress['scheduled_refresh'](self.root)
        self.assertFalse(stable['homepage_changed'])
        self.assertEqual(stable['new_candidates'], [])
        self.assertEqual(list(self.page.parent.glob('*.md')), [page])

    def test_industry_top_level_handoff_then_filter_revision(self):
        proof = self.put(self.industry / 'HANDOFF.md', '行业简报初稿采用标题与摘要联合筛选。')
        self.cycle('industry-brief', '行业简报', proof, '标题与摘要联合筛选。',
                   '复查漏掉的正题论文，更新排除词并重跑历史样本。')

    def test_slides_layout_change_keeps_manuscript_separate_and_discoverable(self):
        proof = self.put(self.writing / '20261218_HANDOFF_slides.md', '框架图使用原生可编辑对象。')
        paper = self.put(self.writing / 'HANDOFF_manuscript.md', '论文改稿交接')
        self.cycle('slides-framework', 'PPT 框架图', proof, '框架图保留可编辑对象。',
                   '修正连线后再次检查每个形状都可编辑。', neighbor=paper)

    def test_ops_followup_excludes_sibling_wiki_and_sensitive_logs(self):
        proof = self.put(self.ops / 'HANDOFF_2026-12-14_ops-v039-recall.md', 'v0.3.9 回退条件已记录。')
        wiki = self.put(self.ops / 'HANDOFF_wiki.md', 'Wiki 交接')
        private = self.put(self.ops / 'HANDOFF_access_token.md', 'EXCLUDED_FIXTURE')
        log = self.put(self.ops / 'service-credentials.log', 'EXCLUDED_FIXTURE')
        for path in (private, log):
            with self.assertRaises(watch.WatchError):
                watch.enqueue(self.inbox, project='ops-guard', source='fixture', evidence=[path],
                              status='candidate', write=True)
        self.cycle('ops-guard', '运维守卫', proof, '回退条件适用于 v0.3.9。',
                   '目标版本变化，需重新核对验证步骤与回退条件。', neighbor=wiki)
        for path in self.root.rglob('*'):
            if path.is_file():
                data = path.read_bytes()
                self.assertNotIn(b'EXCLUDED_FIXTURE', data)
                self.assertNotIn(private.name.encode(), data)
                self.assertNotIn(log.name.encode(), data)

    def test_existing_research_control_unchanged_by_new_shared_domain(self):
        research_dir = self.parent / 'panel-study'
        report = self.put(research_dir / 'HANDOFF_panel.md', '基线回放与样本边界已核实。')
        name = 'panel-study'
        page = self.page.with_name(name + '.md')
        answers = ['基线回放已核。', '重估与独立筛样待核。', '核对下一份回执。', '暂无。']
        body = '\n'.join(f'- **{key}** {answer}' for key, answer in zip(watch.QUESTIONS, answers))
        self.put(page, f'---\nproject_id: {name}\nmaintenance_owner: lead-researcher\n'
                 f'checked_at: 2026-12-17\nsource_as_of: 2026-12-17\n---\n{body}\n')
        legacy = dict(id=name, title='纵向面板对照研究', watch=[str(report)])
        self.cfg.write_text(json.dumps({name: legacy}), encoding='utf-8')
        first = self.refresh()['projects'][name]['stamp']
        progress['refresh'](self.root, True, watch=watch, review=(name, first))
        saved = page.read_bytes()
        before = self.refresh()['projects'][name]
        self.assertEqual(before['issues'], [])

        other = self.put(self.industry / 'HANDOFF.md', '简报交接')
        self.assertEqual(self.register(self.shared('industry', other))['status'], 'refreshed')
        self.assertEqual(self.projects()[name], legacy)
        self.assertEqual(self.refresh()['projects'][name], before)
        self.assertEqual(self.scan(), [])

        self.put(report, '新增独立复核意见，限域通过，重估另核。')
        result = progress['scheduled_refresh'](self.root)
        after = result['projects'][name]
        self.assertEqual(result['new_candidates'], [name])
        self.assertNotEqual(after['stamp'], before['stamp'])
        self.assertTrue(after['issues'])
        self.assertEqual(page.read_bytes(), saved)
        self.assertFalse(progress['scheduled_refresh'](self.root)['homepage_changed'])
