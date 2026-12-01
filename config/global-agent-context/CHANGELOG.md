# Changelog — Global Agent Context Engineering Starter

## v1.0.0 (2026-12-01)

- Initial public release of the single-source Context Engineering starter for `Claude Code`, `Codex CLI`, and `Antigravity CLI`.
- Added modular rule templates (`rules/common-core.md`, `claude-extra.md`, `codex-extra.md`, `agy-extra.md`).
- Added cross-platform compiler `sync_agent_context.py` (`--dry-run`, `--sync`, `--check`, `--rollback`) solving Codex CLI unexpanded `@import` limitation via static inlining while keeping `@import` for Claude Code and Antigravity CLI.
- Enforced line-count budgets (`common <= 95`, `claude <= 120`, `codex <= 160`, `gemini <= 90`) and automated backup/rollback.
