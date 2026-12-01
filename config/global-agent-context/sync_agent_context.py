#!/usr/bin/env python3
"""Portable single-source Context Engineering compiler for Claude Code, Codex CLI, and Antigravity CLI (v1.0.1)."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
from pathlib import Path

REQUIRED_RULES = ("common-core.md", "claude-extra.md", "codex-extra.md", "agy-extra.md")
CLIENT_KEYS = ("claude", "codex", "gemini")
MANAGED_MARKER = "Managed by sync_agent_context.py;"
LINE_LIMITS = {
    "common": 95,
    "claude": 120,
    "codex": 180,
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


def local_rule_filename(key: str) -> str:
    return f"{key}-local.md"


def render_targets(
    rules_dir: Path,
    home: Path,
    extra_locals: dict[str, str] | None = None,
) -> tuple[str, dict[str, str]]:
    missing = [name for name in REQUIRED_RULES if not (rules_dir / name).is_file()]
    if missing:
        raise RuntimeError(f"Missing rule files in {rules_dir}: {', '.join(missing)}")

    home_posix = home.as_posix()
    footer = f"<!-- {MANAGED_MARKER} edit {home_posix}/.agents/rules/ -->\n"

    common = (rules_dir / "common-core.md").read_text(encoding="utf-8").replace("{{HOME}}", home_posix).strip()
    claude_body = (rules_dir / "claude-extra.md").read_text(encoding="utf-8").replace("{{HOME}}", home_posix).strip()
    codex_body = (rules_dir / "codex-extra.md").read_text(encoding="utf-8").replace("{{HOME}}", home_posix).strip()
    agy_body = (rules_dir / "agy-extra.md").read_text(encoding="utf-8").replace("{{HOME}}", home_posix).strip()

    if "{{INLINE_COMMON_CORE}}" not in codex_body:
        raise RuntimeError("codex-extra.md must contain '{{INLINE_COMMON_CORE}}' placeholder.")
    codex_body = codex_body.replace("{{INLINE_COMMON_CORE}}", common)

    # Attach migrated or user-authored <client>-local.md rules so pre-existing personal rules stay active
    locals_map: dict[str, str] = {}
    for key in CLIENT_KEYS:
        if extra_locals and key in extra_locals:
            locals_map[key] = extra_locals[key].strip()
        else:
            local_file = rules_dir / local_rule_filename(key)
            if local_file.is_file():
                locals_map[key] = local_file.read_text(encoding="utf-8").strip()
            else:
                locals_map[key] = ""

    if locals_map["claude"]:
        claude_body += f"\n\n@{home_posix}/.agents/rules/{local_rule_filename('claude')}"
    if locals_map["gemini"]:
        agy_body += f"\n\n@[本机原有个人规则]({home_posix}/.agents/rules/{local_rule_filename('gemini')})"
    if locals_map["codex"]:
        # Sanitize any standalone @ lines when inlining into Codex so Codex never gets unexpanded @ imports
        safe_codex_local = "\n".join(
            f"# [migrated-import] {ln}" if re.match(r"^\s*@\S+", ln) else ln
            for ln in locals_map["codex"].splitlines()
        )
        codex_body += f"\n\n## 7. 本机原有个人规则（自动保留）\n\n{safe_codex_local}"

    rendered = {
        "claude": f"{claude_body}\n\n{footer}",
        "codex": f"{codex_body}\n\n{footer}",
        "gemini": f"{agy_body}\n\n{footer}",
    }
    return f"{common}\n", rendered


def validate(common: str, rendered: dict[str, str], paths: dict[str, Path], check_live: bool) -> list[str]:
    errors: list[str] = []
    if count_lines(common) > LINE_LIMITS["common"]:
        errors.append(f"common-core.md exceeds {LINE_LIMITS['common']} lines ({count_lines(common)})")

    for key in CLIENT_KEYS:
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
            if target_path.is_symlink():
                errors.append(f"Target is still an unreplaced symlink: {target_path} -> {os.readlink(target_path)}")
            elif not target_path.is_file():
                errors.append(f"Missing target file: {target_path}")
            elif target_path.read_text(encoding="utf-8") != text:
                errors.append(f"Out of sync: {target_path}")
    return errors


def inspect_existing_target(target: Path) -> tuple[str, str | None, str | None]:
    """Return (kind, link_target, readable_text) without mutating target or its symlink destination."""
    if target.is_symlink():
        link_dest = os.readlink(target)
        resolved_text = None
        try:
            if target.is_file():
                resolved_text = target.read_text(encoding="utf-8")
        except OSError:
            resolved_text = None
        return ("symlink", link_dest, resolved_text)
    if target.is_file():
        return ("regular", None, target.read_text(encoding="utf-8"))
    return ("absent", None, None)


def collect_unmanaged_migrations(
    paths: dict[str, Path],
    installed_rules: Path,
    discard_existing: bool,
) -> dict[str, str]:
    """Discover unmanaged existing rules to migrate into <client>-local.md so zero user rules are lost."""
    migrations: dict[str, str] = {}
    if discard_existing:
        return migrations
    for key in CLIENT_KEYS:
        local_path = installed_rules / local_rule_filename(key)
        if local_path.is_file():
            continue
        kind, _, text = inspect_existing_target(paths[key])
        if kind in ("regular", "symlink") and text and MANAGED_MARKER not in text:
            cleaned = text.strip()
            if cleaned:
                migrations[key] = cleaned
    return migrations


def do_sync(args: argparse.Namespace) -> int:
    paths = resolve_paths(Path(args.target_home))
    script_rules = Path(__file__).resolve().parent / "rules"
    installed_rules = paths["installed_rules"]

    # Determine rule source and whether rules dir needs seeding/overwriting
    seed_from_bundle = False
    overwrite_existing_rules = False
    if script_rules.is_dir() and script_rules.resolve() != installed_rules.resolve():
        if not installed_rules.exists():
            seed_from_bundle = True
            source_rules = script_rules
        elif args.overwrite_rules:
            seed_from_bundle = True
            overwrite_existing_rules = True
            source_rules = script_rules
        else:
            source_rules = installed_rules
    else:
        source_rules = installed_rules if installed_rules.is_dir() else script_rules

    pending_migrations = collect_unmanaged_migrations(paths, installed_rules, args.discard_existing)
    extra_locals: dict[str, str] = {}
    for key in CLIENT_KEYS:
        existing_local = installed_rules / local_rule_filename(key)
        if key in pending_migrations:
            extra_locals[key] = pending_migrations[key]
        elif existing_local.is_file():
            extra_locals[key] = existing_local.read_text(encoding="utf-8")

    common, rendered = render_targets(source_rules, paths["home"], extra_locals=extra_locals)
    errors = validate(common, rendered, paths, check_live=False)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    if args.dry_run:
        for key in CLIENT_KEYS:
            kind, link_dest, _ = inspect_existing_target(paths[key])
            note = f" [will unlink symlink -> {link_dest}]" if kind == "symlink" else ""
            mig = f" [will preserve existing rules -> {local_rule_filename(key)}]" if key in pending_migrations else ""
            print(f"[DRY-RUN] {paths[key]} ({count_lines(rendered[key])}/{LINE_LIMITS[key]} lines){note}{mig}")
        return 0

    # Check idempotency: if nothing changes (no symlink, no rule overwrite, no migration, identical content), skip backup & write
    already_synced = (
        not seed_from_bundle
        and not pending_migrations
        and all(
            not paths[k].is_symlink() and paths[k].is_file() and paths[k].read_text(encoding="utf-8") == rendered[k]
            for k in CLIENT_KEYS
        )
    )
    if already_synced:
        print("Already up to date (0 files changed, no redundant backup created).")
        return 0

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_dir = paths["backup_root"] / stamp
    manifest: dict[str, object] = {
        "created_at": stamp,
        "home": str(paths["home"]),
        "targets": {},
        "created_local_migrations": [],
        "backed_up_rules": [],
    }

    # Backup existing ~/.agents/rules/*.md before --overwrite-rules touches them
    if overwrite_existing_rules and installed_rules.is_dir():
        rules_bak = backup_dir / "rules"
        rules_bak.mkdir(parents=True, exist_ok=True)
        backed_rules = []
        for item in sorted(installed_rules.glob("*.md")):
            if item.is_file():
                shutil.copy2(item, rules_bak / item.name)
                backed_rules.append(item.name)
        manifest["backed_up_rules"] = backed_rules

    if seed_from_bundle:
        installed_rules.mkdir(parents=True, exist_ok=True)
        for name in REQUIRED_RULES:
            shutil.copy2(script_rules / name, installed_rules / name)

    # Write migrated <client>-local.md files
    installed_rules.mkdir(parents=True, exist_ok=True)
    created_locals = []
    for key, text in pending_migrations.items():
        local_path = installed_rules / local_rule_filename(key)
        local_path.write_text(f"{text}\n", encoding="utf-8")
        created_locals.append(local_path.name)
        print(f"Preserved pre-existing {key} rules -> {local_path}")
    manifest["created_local_migrations"] = created_locals

    # Backup & write each client target safely (unlinking symlinks FIRST so symlink targets are NEVER overwritten!)
    targets_meta: dict[str, dict[str, str | None]] = {}
    for key in CLIENT_KEYS:
        target = paths[key]
        kind, link_dest, resolved_text = inspect_existing_target(target)
        entry: dict[str, str | None] = {"kind": kind, "link_target": link_dest, "backup_file": None}
        if kind == "symlink":
            backup_dir.mkdir(parents=True, exist_ok=True)
            if resolved_text is not None:
                snap_name = f"{key}-symlink-resolved.bak"
                (backup_dir / snap_name).write_text(resolved_text, encoding="utf-8")
                entry["resolved_snapshot"] = snap_name
            target.unlink()
            print(f"Unlinked symlink {target} -> {link_dest} (symlink source file left untouched)")
        elif kind == "regular":
            backup_dir.mkdir(parents=True, exist_ok=True)
            bak_name = f"{key}-{target.name}"
            shutil.copy2(target, backup_dir / bak_name)
            entry["backup_file"] = bak_name

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered[key], encoding="utf-8")
        targets_meta[key] = entry

    manifest["targets"] = targets_meta
    backup_dir.mkdir(parents=True, exist_ok=True)
    (backup_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Install helper script with .py (cross-platform) + extensionless alias on POSIX
    bin_dir = paths["home"] / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    py_dest = bin_dir / "sync_agent_context.py"
    if Path(__file__).resolve() != py_dest.resolve():
        shutil.copy2(Path(__file__).resolve(), py_dest)
        py_dest.chmod(0o755)
    if os.name != "nt":
        posix_dest = bin_dir / "sync-agent-context"
        if Path(__file__).resolve() != posix_dest.resolve():
            shutil.copy2(Path(__file__).resolve(), posix_dest)
            posix_dest.chmod(0o755)

    print(f"Backup saved to: {backup_dir}")
    print(f"Rules SSoT     : {installed_rules}")
    for key in CLIENT_KEYS:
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
    for key in CLIENT_KEYS:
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

    manifest_path = backup_dir / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        targets_meta = manifest.get("targets", {})
        for key in CLIENT_KEYS:
            target = paths[key]
            info = targets_meta.get(key, {})
            kind = info.get("kind")
            if os.path.lexists(target):
                target.unlink()
            if kind == "symlink":
                link_dest = info["link_target"]
                target.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(link_dest, target)
                print(f"Restored symlink {target} -> {link_dest}")
            elif kind == "regular":
                src = backup_dir / info["backup_file"]
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target)
                print(f"Restored file {target} <- {src}")
            elif kind == "absent":
                print(f"Removed newly-created {target} (was absent before install)")

        for local_name in manifest.get("created_local_migrations", []):
            local_file = paths["installed_rules"] / local_name
            if local_file.is_file():
                local_file.unlink()
                print(f"Removed migrated {local_file}")

        for rule_name in manifest.get("backed_up_rules", []):
            src_rule = backup_dir / "rules" / rule_name
            if src_rule.is_file():
                paths["installed_rules"].mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_rule, paths["installed_rules"] / rule_name)
                print(f"Restored rule {paths['installed_rules'] / rule_name}")
        return 0

    # Legacy fallback when rolling back pre-v1.0.1 backups without manifest.json
    restored = 0
    for key in CLIENT_KEYS:
        target = paths[key]
        src = backup_dir / f"{key}-{target.name}"
        if src.is_file():
            if os.path.lexists(target):
                target.unlink()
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
    group.add_argument("--rollback", metavar="BACKUP_DIR_OR_STAMP", help="Restore files/symlinks from backup")
    parser.add_argument("--dry-run", action="store_true", help="Preview sync without writing files")
    parser.add_argument("--overwrite-rules", action="store_true", help="Overwrite ~/.agents/rules/*.md from bundle (backs up existing rules)")
    parser.add_argument("--discard-existing", action="store_true", help="Do not migrate pre-existing unmanaged rules into <client>-local.md")
    parser.add_argument("--target-home", default=str(Path.home()), help="Override home directory (for testing)")
    args = parser.parse_args()

    if args.rollback:
        return do_rollback(args)
    if args.check:
        return do_check(args)
    return do_sync(args)


if __name__ == "__main__":
    raise SystemExit(main())
