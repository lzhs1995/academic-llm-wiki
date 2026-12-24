# Changelog — Global Agent Context Engineering Starter

## v1.2.0 (2026-12-25)

- Document who verifies a progress update, shared-folder scoped enrollment (`scope="shared"`), and preserving each project's existing rule entry point.
- Use configurable `40 GB` maintenance and `20 GB` write thresholds in the example; note that the starter installs Markdown guidance only (no global hooks installed).
- Clarify client-scoped plan output phrasing and keep generated-file checks separate from live client loading verification.

## v1.1.0 (2026-12-01)

- **Distilled Full-Year Engineering & Research Principles**: Expanded `rules/common-core.md` with 9 high-frequency battle-tested rules distilled from 400+ real multi-agent workflows:
  1. Human-usable deliverables & anti-black-box `1-2-3` manual operation steps;
  2. Explicit `/plan` & "restate intent + boundaries before planning" contract;
  3. Incremental merge of mid-task supplementary prompts without dropping original goals or running experiments;
  4. End-to-end verification (`file written != live working`) & autonomous troubleshooting without offloading manual retests/reboots to the user;
  5. Check existing skills/configs before reinventing wheels & never overwrite or hide unrelated features;
  6. Four-axis cross-model plan/code review (`source code + live state + original goal + honest metrics`);
  7. Open-source evaluation triad via `gh` CLI (`source + Issues + PRs`) before adopting into skills;
  8. Permanent off-limits protection for agent session histories (`~/.codex`, `~/.claude`), local LLM weights (`~/.ollama`), and raw research data;
  9. Cross-session module/chapter ownership check before modifying shared artifacts.

## v1.0.2 (2026-12-01)

- **Relative `@import` Rewriting on Migration**: Relative `@path` and `@[label](path)` directives in `CLAUDE.md` / `GEMINI.md` are rewritten to absolute paths on migration.
- **Large Legacy `AGENTS.md` Compatibility, Direct-Edit SHA Warnings & Rollback Preservation**.

## v1.0.1 (2026-12-01)

- **Security / Safety Fix (B1)**: Symlink-safe `--sync` and exact symlink `--rollback`, zero-loss personal rule migration (`<client>-local.md`), idempotency, and Windows `py` CLI docs.

## v1.0.0 (2026-12-01)

- Initial public release.
