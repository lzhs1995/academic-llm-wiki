#!/usr/bin/env python3
"""Portable single-source Context Engineering compiler for Claude Code, Codex CLI, and Antigravity CLI."""
from __future__ import annotations

import argparse
import datetime as dt
import re
import shutil
import sys
from pathlib import Path

REQUIRED_RULES = ("common-core.md", "claude-extra.md", "codex-extra.md", "agy-extra.md")
LINE_LIMITS = {
    "common": 95,
    "claude": 120,
    "codex": 160,
    "gemini": 90,
}


def count_lines(text: str) -> int:
    return len(text.splitlines())


def resolve_paths(target_home: Path) -> dict[str, Path]:
    home = target_home.expanduser().resolve()
    return {
        "home": home,
        "installed_rules": home / ".agents" / "rules",
        "backup_root": home / ".local" / "state" / "agent-context-backups",
        "claude": home / ".claude" / "CLAUDE.md",
        "codex": home / ".codex" / "AGENTS.md",
        "gemini": home / ".gemini" / "GEMINI.md",
    }


def render_targets(rules_dir: Path, home: Path) -> tuple[str, dict[str, str]]:
    missing = [name for name in REQUIRED_RULES if not (rules_dir / name).is_file()]
    if missing:
        raise RuntimeError(f"Missing rule files in {rules_dir}: {', '.join(missing)}")

    home_posix = home.as_posix()
    footer = f"<!-- Managed by sync_agent_context.py; edit {home_posix}/.agents/rules/ -->\n"

    common = (rules_dir / "common-core.md").read_text(encoding="utf-8").replace("{{HOME}}", home_posix).strip()
    claude_extra = (rules_dir / "claude-extra.md").read_text(encoding="utf-8").replace("{{HOME}}", home_posix).strip()
    codex_extra = (rules_dir / "codex-extra.md").read_text(encoding="utf-8").replace("{{HOME}}", home_posix).strip()
    agy_extra = (rules_dir / "agy-extra.md").read_text(encoding="utf-8").replace("{{HOME}}", home_posix).strip()

    if "{{INLINE_COMMON_CORE}}" not in codex_extra:
        raise RuntimeError("codex-extra.md must contain '{{INLINE_COMMON_CORE}}' placeholder.")

    rendered = {
        "claude": f"{claude_extra}\n\n{footer}",
        "codex": f"{codex_extra.replace('{{INLINE_COMMON_CORE}}', common)}\n\n{footer}",
        "gemini": f"{agy_extra}\n\n{footer}",
    }
    return f"{common}\n", rendered


def validate(common: str, rendered: dict[str, str], paths: dict[str, Path], check_live: bool) -> list[str]:
    errors: list[str] = []
    if count_lines(common) > LINE_LIMITS["common"]:
        errors.append(f"common-core.md exceeds {LINE_LIMITS['common']} lines ({count_lines(common)})")

    for key in ("claude", "codex", "gemini"):
        text = rendered[key]
        lines = count_lines(text)
        limit = LINE_LIMITS[key]
        target_path = paths[key]
        if lines > limit:
            errors.append(f"{target_path} exceeds {limit} lines ({lines})")
        if key == "codex":
            for idx, line in enumerate(text.splitlines(), 1):
                if re.match(r"^\s*@\S+", line):
                    errors.append(f"{target_path}:{idx} contains unexpanded @ import (unsupported by Codex): {line}")
        if check_live:
            if not target_path.is_file():
                errors.append(f"Missing target file: {target_path}")
            elif target_path.read_text(encoding="utf-8") != text:
                errors.append(f"Out of sync: {target_path}")
    return errors


def do_sync(args: argparse.Namespace) -> int:
    paths = resolve_paths(Path(args.target_home))
    script_rules = Path(__file__).resolve().parent / "rules"
    installed_rules = paths["installed_rules"]

    # Seed ~/.agents/rules/ on first install if running from starter bundle
    if script_rules.is_dir() and script_rules.resolve() != installed_rules.resolve():
        if not installed_rules.exists() or args.overwrite_rules:
            if not args.dry_run:
                installed_rules.mkdir(parents=True, exist_ok=True)
                for name in REQUIRED_RULES:
                    shutil.copy2(script_rules / name, installed_rules / name)
            source_rules = script_rules
        else:
            source_rules = installed_rules
    else:
        source_rules = installed_rules if installed_rules.is_dir() else script_rules

    common, rendered = render_targets(source_rules, paths["home"])
    errors = validate(common, rendered, paths, check_live=False)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    if args.dry_run:
        for key in ("claude", "codex", "gemini"):
            print(f"[DRY-RUN] {paths[key]} ({count_lines(rendered[key])}/{LINE_LIMITS[key]} lines)")
        return 0

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = paths["backup_root"] / stamp
    backed_up = False
    for key in ("claude", "codex", "gemini"):
        target = paths[key]
        if target.is_file():
            backup_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, backup_dir / f"{key}-{target.name}")
            backed_up = True
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered[key], encoding="utf-8")

    # Also copy helper script into ~/.local/bin/sync-agent-context for easy future edits
    local_bin_script = paths["home"] / ".local" / "bin" / "sync-agent-context"
    local_bin_script.parent.mkdir(parents=True, exist_ok=True)
    if Path(__file__).resolve() != local_bin_script.resolve():
        shutil.copy2(Path(__file__).resolve(), local_bin_script)
        local_bin_script.chmod(0o755)

    if backed_up:
        print(f"Backup saved to: {backup_dir}")
    print(f"Rules SSoT     : {installed_rules}")
    for key in ("claude", "codex", "gemini"):
        txt = rendered[key]
        print(f"Synced {key:<6}  : {paths[key]} ({count_lines(txt)}/{LINE_LIMITS[key]} lines, {len(txt.encode('utf-8'))} B)")
    return 0


def do_check(args: argparse.Namespace) -> int:
    paths = resolve_paths(Path(args.target_home))
    rules_dir = paths["installed_rules"]
    if not rules_dir.is_dir():
        rules_dir = Path(__file__).resolve().parent / "rules"
    common, rendered = render_targets(rules_dir, paths["home"])
    errors = validate(common, rendered, paths, check_live=True)
    if errors:
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        return 1
    print(f"OK common : {rules_dir / 'common-core.md'} ({count_lines(common)}/{LINE_LIMITS['common']} lines)")
    for key in ("claude", "codex", "gemini"):
        txt = rendered[key]
        print(f"OK {key:<6} : {paths[key]} ({count_lines(txt)}/{LINE_LIMITS[key]} lines, {len(txt.encode('utf-8'))} B)")
    return 0


def do_rollback(args: argparse.Namespace) -> int:
    paths = resolve_paths(Path(args.target_home))
    backup_dir = Path(args.rollback).expanduser()
    if not backup_dir.is_dir():
        candidate = paths["backup_root"] / args.rollback
        if candidate.is_dir():
            backup_dir = candidate
        else:
            print(f"ERROR: Backup directory not found: {args.rollback}", file=sys.stderr)
            return 1
    restored = 0
    for key in ("claude", "codex", "gemini"):
        target = paths[key]
        src = backup_dir / f"{key}-{target.name}"
        if src.is_file():
            shutil.copy2(src, target)
            print(f"Restored {target} <- {src}")
            restored += 1
    if restored == 0:
        print(f"ERROR: No matching backup files found in {backup_dir}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--sync", action="store_true", help="Install rules and compile all 3 global MD files")
    group.add_argument("--check", action="store_true", help="Verify line limits and sync consistency")
    group.add_argument("--rollback", metavar="BACKUP_DIR_OR_STAMP", help="Restore backed-up files")
    parser.add_argument("--dry-run", action="store_true", help="Preview sync without writing files")
    parser.add_argument("--overwrite-rules", action="store_true", help="Overwrite existing ~/.agents/rules/*.md from bundle")
    parser.add_argument("--target-home", default=str(Path.home()), help="Override home directory (for testing)")
    args = parser.parse_args()

    if args.rollback:
        return do_rollback(args)
    if args.check:
        return do_check(args)
    return do_sync(args)


if __name__ == "__main__":
    raise SystemExit(main())
