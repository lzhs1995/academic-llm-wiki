@{{HOME}}/.agents/rules/common-core.md

## Claude Code 专属补充约定（示例，可按需增删）

- **日常会话保持轻量**：不在全局 `Stop` 钩子做阻塞式输出改写，保证普通问答低延迟结束。
- **后台轮询需显式授权**：仅在启用 `/loop` 或用户明确要求持续跟进时做定时状态轮询；普通单次子任务完成后汇报一次即止。
- **个人专属规则扩展**：可在同目录或 `~/.agents/rules/claude-local.md` 追加仅对 Claude Code 生效的习惯。
