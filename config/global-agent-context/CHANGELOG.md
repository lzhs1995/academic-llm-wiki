# Changelog — Global Agent Context Engineering Starter

## v1.0.1 (2026-12-01)

- **Security / Safety Fix (B1)**: Never write through symlinks. When `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, or `~/.gemini/GEMINI.md` is a symlink (e.g., pointing to `~/dotfiles/AGENTS.md`), `--sync` records `os.readlink` in `manifest.json`, unlinks the symlink without touching the symlink's target file, writes a regular file, and restores the exact symlink on `--rollback`.
- **Zero-Loss Personal Rule Migration**: Unmanaged pre-existing rules in `CLAUDE.md`, `AGENTS.md`, or `GEMINI.md` are automatically migrated to `~/.agents/rules/<client>-local.md` and kept active (`@import` for Claude/Antigravity, static inline for Codex) unless `--discard-existing` is passed.
- **Clean Manifest Rollback & Idempotency**: `--sync` skips writing/backing up when targets are already up to date; `--overwrite-rules` backs up `~/.agents/rules/*.md` before overwriting; `--rollback` deletes files that did not exist prior to installation.
- **Cross-Platform CLI & Terminology Polish**: Installed helper includes `.py` extension (`~/.local/bin/sync_agent_context.py`) alongside POSIX `sync-agent-context`, added explicit Windows `py` / `python` instructions, generalized collaboration terminology, and aligned exact line counts in the companion guide.

## v1.0.0 (2026-12-01)

- Initial public release of the single-source Context Engineering starter for `Claude Code`, `Codex CLI`, and `Antigravity CLI`.
