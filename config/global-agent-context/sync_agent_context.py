#!/usr/bin/env python3
"""Portable single-source Context Engineering compiler for Claude Code, Codex CLI, and Antigravity CLI (v1.1.0)."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

REQUIRED_RULES = ("common-core.md", "claude-extra.md", "codex-extra.md", "agy-extra.md")
CLIENT_KEYS = ("claude", "codex", "gemini")
MANAGED_MARKER = "Managed by sync_agent_context.py;"
CODEX_MAX_BYTES = 32768
LINE_LIMITS = {
    "common": 95,
    "claude": 120,
    "codex": 180,
    "gemini": 90,
}

MD_LINK_IMPORT_RE = re.compile(r"^(\s*@\[[^\]]*\]\()([^)]+)(\)\s*)$")
BARE_AT_IMPORT_RE = re.compile(r"^(\s*@)(?![\[/~/]|https?:|file:)(\S+)(\s*)$")


def count_lines(text: str) -> int:
    return len(text.splitlines())


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def resolve_paths(target_home: Path) -> dict[str, Path]:
    home = target_home.expanduser().resolve()
    backup_root = home / ".local" / "state" / "agent-context-backups"
    return {
        "home": home,
        "installed_rules": home / ".agents" / "rules",
        "backup_root": backup_root,
        "state_file": backup_root / "last-sync-state.json",
        "claude": home / ".claude" / "CLAUDE.md",
        "codex": home / ".codex" / "AGENTS.md",
        "gemini": home / ".gemini" / "GEMINI.md",
    }


def local_rule_filename(key: str) -> str:
    return f"{key}-local.md"


def rewrite_relative_imports(text: str, target_path: Path) -> str:
    """Rewrite relative @path and @[label](path) imports against target_path.parent so moving to ~/.agents/rules/ keeps them valid."""
    link_parent = target_path.parent
    resolved_parent = None
    if target_path.is_symlink():
        try:
            resolved_parent = target_path.resolve().parent
        except OSError:
            resolved_parent = None

    def to_abs(raw_ref: str) -> str:
        ref = raw_ref.strip()
        if not ref or ref.startswith(("/", "~", "http://", "https://", "file://")):
            return raw_ref
        cand_link = link_parent / ref
        if cand_link.exists() or resolved_parent is None:
            return os.path.abspath(cand_link).replace("\\", "/")
        cand_resolved = resolved_parent / ref
        if cand_resolved.exists():
            return os.path.abspath(cand_resolved).replace("\\", "/")
        return os.path.abspath(cand_link).replace("\\", "/")

    out_lines: list[str] = []
    for line in text.splitlines():
        m_link = MD_LINK_IMPORT_RE.match(line)
        if m_link:
            prefix, ref, suffix = m_link.groups()
            out_lines.append(f"{prefix}{to_abs(ref)}{suffix}")
            continue
        m_bare = BARE_AT_IMPORT_RE.match(line)
        if m_bare:
            prefix, ref, suffix = m_bare.groups()
            # Treat @token as file import if it has a path separator, file extension, or exists in target dir
            if "/" in ref or "\\" in ref or "." in Path(ref).name or (link_parent / ref).exists():
                out_lines.append(f"{prefix}{to_abs(ref)}{suffix}")
                continue
        out_lines.append(line)
    return "\n".join(out_lines)


def render_targets(
    rules_dir: Path,
    home: Path,
    extra_locals: dict[str, str] | None = None,
) -> tuple[str, dict[str, str], dict[str, str]]:
    """Return (common_text, full_rendered, base_rendered_without_locals)."""
    missing = [name for name in REQUIRED_RULES if not (rules_dir / name).is_file()]
    if missing:
        raise RuntimeError(f"Missing rule files in {rules_dir}: {', '.join(missing)}")

    home_posix = home.as_posix()
    footer = f"<!-- {MANAGED_MARKER} edit {home_posix}/.agents/rules/ -->\n"

    common = (rules_dir / "common-core.md").read_text(encoding="utf-8").replace("{{HOME}}", home_posix).strip()
    claude_base = (rules_dir / "claude-extra.md").read_text(encoding="utf-8").replace("{{HOME}}", home_posix).strip()
    codex_base_tpl = (rules_dir / "codex-extra.md").read_text(encoding="utf-8").replace("{{HOME}}", home_posix).strip()
    agy_base = (rules_dir / "agy-extra.md").read_text(encoding="utf-8").replace("{{HOME}}", home_posix).strip()

    if "{{INLINE_COMMON_CORE}}" not in codex_base_tpl:
        raise RuntimeError("codex-extra.md must contain '{{INLINE_COMMON_CORE}}' placeholder.")
    codex_base = codex_base_tpl.replace("{{INLINE_COMMON_CORE}}", common)

    base_rendered = {
        "claude": f"{claude_base}\n\n{footer}",
        "codex": f"{codex_base}\n\n{footer}",
        "gemini": f"{agy_base}\n\n{footer}",
    }

    locals_map: dict[str, str] = {}
    for key in CLIENT_KEYS:
        if extra_locals and key in extra_locals:
            locals_map[key] = extra_locals[key].strip()
        else:
            local_file = rules_dir / local_rule_filename(key)
            locals_map[key] = local_file.read_text(encoding="utf-8").strip() if local_file.is_file() else ""

    claude_body = claude_base
    agy_body = agy_base
    codex_body = codex_base

    if locals_map["claude"]:
        claude_body += f"\n\n@{home_posix}/.agents/rules/{local_rule_filename('claude')}"
    if locals_map["gemini"]:
        agy_body += f"\n\n@[本机原有个人规则]({home_posix}/.agents/rules/{local_rule_filename('gemini')})"
    if locals_map["codex"]:
        safe_codex_local = "\n".join(
            f"# [migrated-import] {ln}" if re.match(r"^\s*@\S+", ln) else ln
            for ln in locals_map["codex"].splitlines()
        )
        codex_body += f"\n\n## 8. 本机原有个人规则（自动保留）\n\n{safe_codex_local}"

    rendered = {
        "claude": f"{claude_body}\n\n{footer}",
        "codex": f"{codex_body}\n\n{footer}",
        "gemini": f"{agy_body}\n\n{footer}",
    }
    return f"{common}\n", rendered, base_rendered


def validate(
    common: str,
    rendered: dict[str, str],
    base_rendered: dict[str, str],
    paths: dict[str, Path],
    check_live: bool,
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []
    if count_lines(common) > LINE_LIMITS["common"]:
        errors.append(
            f"common-core.md exceeds {LINE_LIMITS['common']} lines ({count_lines(common)}). "
            f"Trim {paths['installed_rules'] / 'common-core.md'} to prevent context rot."
        )

    for key in CLIENT_KEYS:
        text = rendered[key]
        base_text = base_rendered[key]
        lines = count_lines(text)
        base_lines = count_lines(base_text)
        limit = LINE_LIMITS[key]
        target_path = paths[key]

        if key == "codex":
            size_bytes = len(text.encode("utf-8"))
            if base_lines > limit:
                errors.append(
                    f"{target_path} base template exceeds {limit} lines ({base_lines}). "
                    f"Trim codex-extra.md or common-core.md in {paths['installed_rules']}."
                )
            elif size_bytes >= CODEX_MAX_BYTES:
                errors.append(
                    f"{target_path} exceeds Codex {CODEX_MAX_BYTES}-byte limit ({size_bytes} B). "
                    f"Trim {paths['installed_rules'] / local_rule_filename('codex')} or pass --discard-existing."
                )
            elif lines > limit:
                warnings.append(
                    f"ADVISORY: {target_path} is {lines} lines (recommended <= {limit}) due to migrated "
                    f"{local_rule_filename('codex')}; consider trimming {paths['installed_rules'] / local_rule_filename('codex')}."
                )
            for idx, line in enumerate(text.splitlines(), 1):
                if re.match(r"^\s*@\S+", line):
                    errors.append(f"{target_path}:{idx} contains unexpanded @ import (unsupported by Codex): {line}")
        else:
            if lines > limit:
                errors.append(
                    f"{target_path} exceeds {limit} lines ({lines}). "
                    f"Move detailed rules into {paths['installed_rules'] / local_rule_filename(key)} or trim extra rules."
                )

        if check_live:
            if target_path.is_symlink():
                errors.append(f"Target is still an unreplaced symlink: {target_path} -> {os.readlink(target_path)}")
            elif not target_path.is_file():
                errors.append(f"Missing target file: {target_path}")
            elif target_path.read_text(encoding="utf-8") != text:
                errors.append(f"Out of sync: {target_path}")
    return errors, warnings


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
    """Discover unmanaged existing rules and rewrite relative @imports before migrating into <client>-local.md."""
    migrations: dict[str, str] = {}
    if discard_existing:
        return migrations
    for key in CLIENT_KEYS:
        local_path = installed_rules / local_rule_filename(key)
        if local_path.is_file():
            continue
        target = paths[key]
        kind, _, text = inspect_existing_target(target)
        if kind in ("regular", "symlink") and text and MANAGED_MARKER not in text:
            cleaned = text.strip()
            if cleaned:
                if key in ("claude", "gemini"):
                    cleaned = rewrite_relative_imports(cleaned, target)
                migrations[key] = cleaned
    return migrations


def load_last_sync_hashes(state_file: Path) -> dict[str, str]:
    if not state_file.is_file():
        return {}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        hashes = data.get("last_synced_sha256", {})
        return hashes if isinstance(hashes, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_last_sync_hashes(state_file: Path, rendered: dict[str, str]) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "last_synced_sha256": {k: sha256_text(rendered[k]) for k in CLIENT_KEYS},
    }
    state_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def do_sync(args: argparse.Namespace) -> int:
    paths = resolve_paths(Path(args.target_home))
    script_rules = Path(__file__).resolve().parent / "rules"
    installed_rules = paths["installed_rules"]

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

    common, rendered, base_rendered = render_targets(source_rules, paths["home"], extra_locals=extra_locals)
    errors, warnings = validate(common, rendered, base_rendered, paths, check_live=False)
    for warn in warnings:
        print(warn, file=sys.stderr)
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

    last_hashes = load_last_sync_hashes(paths["state_file"])
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_dir = paths["backup_root"] / stamp
    manifest: dict[str, object] = {
        "created_at": stamp,
        "home": str(paths["home"]),
        "targets": {},
        "created_local_migrations": {},
        "backed_up_rules": [],
    }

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

    installed_rules.mkdir(parents=True, exist_ok=True)
    created_locals: dict[str, str] = {}
    for key, text in pending_migrations.items():
        local_path = installed_rules / local_rule_filename(key)
        content_to_write = f"{text}\n"
        local_path.write_text(content_to_write, encoding="utf-8")
        created_locals[local_path.name] = sha256_text(content_to_write)
        print(f"Preserved pre-existing {key} rules -> {local_path}")
    manifest["created_local_migrations"] = created_locals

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
            # Warn loudly if a previously managed generated file was edited directly on disk
            if (
                resolved_text is not None
                and MANAGED_MARKER in resolved_text
                and key in last_hashes
                and sha256_text(resolved_text) != last_hashes[key]
            ):
                print(
                    f"WARNING: Direct manual/client edit detected in generated file {target}! "
                    f"Your modified file was backed up to {backup_dir / bak_name}. "
                    f"Move permanent additions into {installed_rules / local_rule_filename(key)} so they survive --sync.",
                    file=sys.stderr,
                )

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered[key], encoding="utf-8")
        targets_meta[key] = entry

    manifest["targets"] = targets_meta
    backup_dir.mkdir(parents=True, exist_ok=True)
    (backup_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    save_last_sync_hashes(paths["state_file"], rendered)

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
    common, rendered, base_rendered = render_targets(rules_dir, paths["home"])
    errors, warnings = validate(common, rendered, base_rendered, paths, check_live=True)
    for warn in warnings:
        print(warn, file=sys.stderr)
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

        created_migrations = manifest.get("created_local_migrations", {})
        if isinstance(created_migrations, list):
            created_migrations = {name: None for name in created_migrations}
        for local_name, created_sha in created_migrations.items():
            local_file = paths["installed_rules"] / local_name
            if not local_file.is_file():
                continue
            current_sha = sha256_text(local_file.read_text(encoding="utf-8"))
            if created_sha is not None and current_sha != created_sha:
                archived = backup_dir / f"edited-{local_name}"
                shutil.move(str(local_file), str(archived))
                print(
                    f"WARNING: {local_file} was edited after install; preserved copy moved to {archived}",
                    file=sys.stderr,
                )
            else:
                local_file.unlink()
                print(f"Removed untouched migrated {local_file}")

        for rule_name in manifest.get("backed_up_rules", []):
            src_rule = backup_dir / "rules" / rule_name
            if src_rule.is_file():
                paths["installed_rules"].mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_rule, paths["installed_rules"] / rule_name)
                print(f"Restored rule {paths['installed_rules'] / rule_name}")
        return 0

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
