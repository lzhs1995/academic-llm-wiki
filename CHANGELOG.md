# Changelog

All notable changes to Academic LLM Wiki are recorded here. Each entry links to a tagged GitHub release.

## [Unreleased] (planned `v0.2.0`)

### Added

- Deterministic project progress dashboard (`tools/research-progress.py`) with four-question verification, explicit maintainer review tokens (`--review`), read-only live status lookup (`--current`), scheduled refresh (`--scheduled`), and macOS launchd template (`tools/launchd/com.example.research-progress.plist`).
- Cross-domain project registration and bounded discovery in `tools/research-watch.py`: controller-verified `register-project` separating exclusive roots (`scope="exclusive"`) from shared folders (`scope="shared"` + bounded `watch_patterns`), historical `watch` paths no longer claim whole directories, top-level and date-prefixed milestone discovery, per-parent scan quotas with breadth-first traversal, and sensitive/credential/microdata rejection.
- Synthetic `demo-panel` project example (`reports/demo/family-panel.md`, `wiki/status/projects/demo-panel.md`, `config/research-progress.json`), discovery template (`config/research-discovery.example.json`), and practical guides (`docs/research-progress.md`, `docs/auto-deposit-and-discovery.md`).
- Full regression test coverage for progress review, automatic enrollment, shared-directory isolation, quota fairness, and cross-domain scenarios (173 tests total).

### Changed

- Updated `config/global-agent-context/` starter templates and guide to `v1.2.0` (configurable `40 GB` / `20 GB` disk examples, shared-directory enrollment guidance, and explicit separation of file checks from live client loading).

## [global-agent-context-v1.1.0] - 2026-12-01

### Added

- Cross-agent engineering rules for hand-off, evidence-backed reviews, GitHub source checks and preservation of protected paths.
- Deterministic acceptance results: package tests 7/7 and the full suite 100/100 passed.

## [global-agent-context-v1.0.2] - 2026-12-01

### Fixed

- Migrated relative imports to absolute paths and preserved edited local rules during rollback.
- Added warnings for edits made directly to generated files and compatibility guidance for long existing Codex rules.

## [global-agent-context-v1.0.1] - 2026-12-01

### Added

- Preserved pre-existing client symlinks and migrated personal rules into local rule files.
- Added idempotent sync and clean rollback behavior, plus Windows startup instructions.

## [global-agent-context-v1.0.0] - 2026-12-01

### Added

- Published a three-client global-rules compiler, a practical guide and four templates.
- Added deterministic CI checks for privacy, line budgets, Codex imports and isolated install/rollback behavior.

[global-agent-context-v1.1.0]: https://github.com/lzhs1995/academic-llm-wiki/releases/tag/global-agent-context-v1.1.0
[global-agent-context-v1.0.2]: https://github.com/lzhs1995/academic-llm-wiki/releases/tag/global-agent-context-v1.0.2
[global-agent-context-v1.0.1]: https://github.com/lzhs1995/academic-llm-wiki/releases/tag/global-agent-context-v1.0.1
[global-agent-context-v1.0.0]: https://github.com/lzhs1995/academic-llm-wiki/releases/tag/global-agent-context-v1.0.0
