# ⛔ 全局生产安全底线示例（可按需修改）：严禁在生产服务器/VPS 直接执行源码编译或镜像构建（docker build / npm build / cargo build 等）；统一在本机或 CI 构建不可变产物后再部署。

{{INLINE_COMMON_CORE}}

## 7. Codex CLI 专属工具与终端约定（静态内联）

- **为何本文件采用静态内联**：Codex CLI 启动时直接拼接 `~/.codex/AGENTS.md` 与项目 `AGENTS.md`，不会自动展开 `@/path/to/file.md` 导入语法。通过 `sync_agent_context.py --sync` 将 `common-core.md` 编译内联至本文件，可避免新会话首轮额外消耗一次 `Read` 工具调用。
- **交互式 CLI 终端边界**：`codex`、`claude` 等交互式 TUI 工具必须在真实终端（TTY）直接运行，禁止包裹在非交互管道或输出截断代理后启动（避免触发 `stdout is not a terminal`）。
