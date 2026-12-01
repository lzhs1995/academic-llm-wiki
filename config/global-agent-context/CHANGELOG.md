# Changelog — Global Agent Context Engineering Starter

## v1.0.2 (2026-12-01)

- **Relative `@import` Rewriting on Migration**: When migrating unmanaged `CLAUDE.md` or `GEMINI.md` into `~/.agents/rules/<client>-local.md`, relative `@path` and `@[label](path)` directives are automatically rewritten to absolute paths resolved against the original file's parent directory so imported rules never break silently.
- **Large Legacy `AGENTS.md` Compatibility**: Base template line limits (`<= 180` lines) are checked independently from migrated `codex-local.md` content (which is checked against Codex's `32 KiB` byte ceiling with an advisory Context-Rot warning when total lines exceed `180`), and actionable guidance is printed on any validation error.
- **Direct-Edit Detection on Managed Targets**: Tracks `last-sync-state.json` SHA-256 digests of generated targets; if a user or client `/memory` command edits `CLAUDE.md`, `AGENTS.md`, or `GEMINI.md` directly, `--sync` prints a prominent warning with the exact backup path instead of silently overwriting.
- **Post-Install `<client>-local.md` Edit Preservation on Rollback**: `manifest.json` records the creation SHA-256 of migrated `*-local.md` files; `--rollback` deletes untouched migrations cleanly, while archiving any user-edited `*-local.md` into the backup directory and printing its preserved path.

## v1.0.1 (2026-12-01)

- **Security / Safety Fix (B1)**: Never write through symlinks; `--sync` records `os.readlink`, unlinks symlinks without touching `dotfiles` targets, and restores symlinks on `--rollback`.
- **Zero-Loss Personal Rule Migration**: Pre-existing unmanaged rules automatically migrate into `~/.agents/rules/<client>-local.md` and stay active.
- **Clean Manifest Rollback, Idempotency & Windows Docs**: Skips redundant backups when up to date, backs up `rules/` on `--overwrite-rules`, cleans newly created files on `--rollback`, and adds Windows `py` instructions.

## v1.0.0 (2026-12-01)

- Initial public release of the single-source Context Engineering starter for `Claude Code`, `Codex CLI`, and `Antigravity CLI`.
