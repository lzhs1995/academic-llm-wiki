#!/usr/bin/env python3
"""Detect changed handoffs and project discovery hints without treating file changes as research adoption."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
START = '<!-- research-progress:start -->'
END = '<!-- research-progress:end -->'
KEYS = ('能用', '还缺', '接下来', '待决定')
MARKER = re.compile(r'(?m)^<!-- reviewed-progress: ([0-9a-f]{64}) -->$')


class ProgressChanged(ValueError):
    """Raised when a tracked file or config changes while refreshing."""


def load_watch():
    spec = importlib.util.spec_from_file_location('research_watch', Path(__file__).with_name('research-watch.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sources(root: Path, config: dict) -> dict[str, str]:
    records = {}
    for pattern in config['watch']:
        path = Path(pattern)
        if '..' in path.parts or '**' in pattern:
            raise ValueError('Only bounded local report paths are allowed')
        base = Path(path.anchor) if path.is_absolute() else root
        if any('*' in part or '?' in part for part in path.parts[:-2]):
            raise ValueError('Unbounded patterns')
        matched = sorted(base.glob(str(path.relative_to(path.anchor)) if path.is_absolute() else pattern))
        if len(matched) > 120:
            raise ValueError('Review report scope')
        if not matched:
            records[pattern] = 'missing'
        for item in matched:
            if item.is_symlink() or not item.is_file() or item.stat().st_size > 4_000_000:
                records[str(item)] = 'unreadable'
                continue
            key = str(item.relative_to(root)) if item.is_relative_to(root) else str(item)
            try:
                records[key] = digest(item.read_bytes())
            except OSError:
                records[key] = 'unreadable'
    if not records:
        raise ValueError('No delivery records configured')
    return records


def inspect_project(root: Path, name: str, cfg: dict) -> dict:
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', name):
        raise ValueError('Invalid project name')
    path = root / 'wiki/status/projects' / (name + '.md')
    page = path.read_text(encoding='utf-8') if path.is_file() and not path.is_symlink() else ''
    meta, _, body = page.partition('\n---\n')

    def field(k: str) -> str:
        m = re.search(r'(?m)^' + k + r':[ \t]*(.+)$', meta)
        return m.group(1).strip().strip("'\"") if m else ''

    data = sources(root, cfg)
    issues = []
    if (not field('maintenance_owner') or field('project_id') != cfg['id']
            or ('maintenance_owner' in cfg and cfg['maintenance_owner'] != field('maintenance_owner'))):
        issues.append('项目或维护者待核')
    date = field('checked_at')[:10]
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date) or not field('source_as_of'):
        issues.append('核查日期或依据待补')
    if any(len(h) != 64 for h in data.values()):
        issues.append('交付依据不可读')
    answers = {}
    for line in body.splitlines()[:9]:
        for key in KEYS:
            prefix = '- **' + key + '** '
            if line.startswith(prefix):
                answers[key] = line[len(prefix):].strip()
    if not all(answers.get(k) for k in KEYS):
        issues.append('四问未完整更新')
    proof = {'files': data, 'owner': field('maintenance_owner'), 'id': cfg['id'], 'date': date,
             'page': digest('\n'.join(l for l in page.splitlines() if not MARKER.fullmatch(l)).encode())}
    stamp = digest(json.dumps(proof, sort_keys=True).encode())
    if MARKER.findall(page) != [stamp]:
        issues.append('原件或项目页有变动，待原主控复核')
    return {'name': name, 'id': cfg['id'], 'title': cfg['title'], 'date': date, 'answers': answers,
            'proof': proof, 'stamp': stamp, 'issues': issues, 'notices': []}


def render(rows: list[dict]) -> str:
    lines = [START, '点项目名看原件和历史。日期是证据核查日。标有待核的内容仅供追溯。', '']
    for row in rows:
        lines.append('### [[wiki/status/projects/' + row['name'] + '|' + row['title'] + ']] · ' + (row['date'] or '待核'))
        if row['issues']:
            lines.append('> **待核对** ' + '，'.join(row['issues']))
        for key in KEYS:
            lines.append('- **' + key + '** ' + row['answers'].get(key, '待原主控补充'))
        lines.append('')
    return '\n'.join(lines + [END])


def scheduled_refresh(root: Path) -> dict:
    # Retry up to 3 times only when a tracked source changes mid-refresh.
    for attempt in range(1, 4):
        try:
            result = refresh(root, True)
            load_watch().finish_navigation(root)
            return dict(result, attempts=attempt)
        except ProgressChanged:
            if attempt == 3:
                raise


def refresh(root: Path, write: bool = False, watch=None, review=None) -> dict:
    watch = watch or load_watch()
    conf = json.loads((root / 'config/research-progress.json').read_text(encoding='utf-8'))
    if not conf:
        raise ValueError('Empty project list')
    home = root / '00_研究总控台.md'
    inbox = root / '.vault-meta/research-inbox'
    with watch.inbox_lock(inbox, write):
        watch.checked_path(home, root)
        text = home.read_text(encoding='utf-8')
        if text.count(START) != 1 or text.count(END) != 1 or text.index(START) > text.index(END):
            raise ValueError('Homepage is missing an unambiguous progress section')
        rows = [inspect_project(root, name, cfg) for name, cfg in conf.items()]
        if review:
            name, expected = review
            row = next((r for r in rows if r['name'] == name), None)
            if not write or not row or row['stamp'] != expected or len(row['issues']) != 1 or not row['issues'][0].startswith('原件'):
                raise ValueError('Review does not match current evidence or four answers')
            path = root / 'wiki/status/projects' / (name + '.md')
            original = path.read_text(encoding='utf-8')
            stamp = '<!-- reviewed-progress: ' + expected + ' -->'
            if MARKER.search(original):
                revised = MARKER.sub(stamp, original)
            else:
                revised = re.sub(r'(?m)^- [*][*]待决定[*][*] .+$', lambda m: m[0] + '\n' + stamp, original, count=1)
            if inspect_project(root, name, conf[name]) != row:
                raise ValueError('Review changed during approval')
            watch.atomic_write(path, revised.encode(), root, digest(original.encode()))
            return {'reviewed': name, 'refresh_required': True}
        section = render(rows)
        pending, discovery = watch.pending_section(root, conf, write)
        if pending:
            section = section.removesuffix(END) + '\n'.join(pending) + END
        revised = text.split(START)[0] + section + text.split(END)[1]
        if write and (any(inspect_project(root, row['name'], conf[row['name']]) != row for row in rows)
                      or json.loads((root / 'config/research-progress.json').read_text(encoding='utf-8')) != conf):
            raise ProgressChanged('Source changed during update, check again')
        queued = []
        for row in rows:
            if not row['issues']:
                continue
            identity = {'kind': 'progress_review', 'project': row['id'], 'version': row['stamp'], 'issues': row['issues']}
            record = dict(identity, evidence=row['proof'], research_decision='not_evaluated', status='candidate')
            _, new = watch.queue_item(inbox, record, identity, write)
            if new:
                queued.append(row['name'])
        if write:
            watch.atomic_write(home, revised.encode(), root, digest(text.encode()))
        return {'write': write, 'homepage_changed': text != revised, 'new_candidates': queued, 'discovery': discovery,
                'projects': {r['name']: {k: r[k] for k in ('date', 'issues', 'stamp', 'notices')} for r in rows}}


def current_status(root: Path, project: str) -> str:
    """Read current local receipts on demand without writing to the dashboard or inbox."""
    config = json.loads((root / 'config/research-progress.json').read_text(encoding='utf-8'))
    selected = [(key, cfg) for key, cfg in config.items() if project in ('all', key, cfg['id'])]
    if not selected or (project != 'all' and len(selected) != 1):
        raise ValueError('项目名未登记或不唯一')
    home = root / '00_研究总控台.md'
    output = []
    for key, cfg in selected:
        for _ in range(3):
            row = inspect_project(root, key, cfg)
            visible = home.read_text(encoding='utf-8') if home.is_file() and not home.is_symlink() else ''
            stable = inspect_project(root, key, cfg) == row
            if stable:
                break
        section = render([row]).split('### ', 1)[1].rsplit(END, 1)[0].rstrip()
        stable = stable and json.loads((root / 'config/research-progress.json').read_text(encoding='utf-8')).get(key) == cfg
        state = ('核查期间原件有变化，请重查' if not stable else
                 '与首页一致' if ('### ' + section + '\n') in visible else '与首页有出入，请以原件为准')
        output.extend(['', f"## {row['title']} · {state}", str(root / 'wiki/status/projects' / (key + '.md'))])
        if not stable:
            continue
        if row['issues']:
            output.append('待核对 · ' + '，'.join(row['issues']))
        output.append('负责人上次记录 · ' + (row['date'] or '日期待核'))
        for k in KEYS:
            text = re.sub(r'\[([^\]]+)\]\(<?[^)]+\)', r'\1', row['answers'].get(k, '待补'))
            output.append(f'- {k}　' + (text if len(text) <= 210 else text[:207] + '…'))
    return '本机原件核查 · ' + datetime.now().astimezone().isoformat(timespec='seconds') + '\n' + '\n'.join(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--scheduled', action='store_true', help='Local refresh only. Log counts without paper contents.')
    parser.add_argument('--review', nargs=2, metavar=('PROJECT', 'CHECKED_SHA'), help='Original maintainer only, after checking all four answers')
    parser.add_argument('--current', metavar='PROJECT', help='Read current local receipts by project key, ID, or all')
    args = parser.parse_args()
    if args.scheduled:
        if args.current is not None or args.review or args.write:
            parser.error('--scheduled must be used alone')
        result = scheduled_refresh(ROOT)
        print(json.dumps(dict(time=datetime.now().astimezone().isoformat(timespec='seconds'),
                              attempts=result['attempts'], projects=len(result['projects']), changed=result['homepage_changed'],
                              queued=len(result['new_candidates']), pending=result['discovery']['pending'],
                              scan_errors=len(result['discovery']['errors']))))
        raise SystemExit(0)
    if args.current is not None:
        if args.write or args.review:
            parser.error('--current is read-only and cannot be combined with --write or --review')
        try:
            print(current_status(ROOT, args.current))
        except (OSError, KeyError, ValueError) as err:
            parser.error(str(err))
        raise SystemExit(0)
    result = refresh(ROOT, args.write, review=args.review)
    if args.review:
        result = refresh(ROOT, True)
    print(json.dumps(result, ensure_ascii=False, indent=2))
