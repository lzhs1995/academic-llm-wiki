# 三端 Agent 全局 Context Engineering 一键同步模板包（Claude Code · Codex · Antigravity）

本模板包将 `Claude Code`、`Codex CLI`、`Antigravity CLI` 三家工具的**全局个人偏好与输出规范**收口到单一维护目录 `~/.agents/rules/`，一键同步到三端配置文件，自动备份原有配置，并强制校验行数上限以防止注意力稀释（Context Rot）。

## 一、为什么不能直接把三端全局文件做成 `ln -s` 软链？

1. **各端有专属特性需要差异化配置**：例如 Antigravity（Gemini 系）需要专门压制情绪化吹捧、覆盖系统内置 `<PLAN>` 免复述禁令、强制画等宽 Unicode 线框表；而 Codex / Claude 有各自的终端与权限习惯，整文件软链会导致三端无法写各自特性。
2. **Codex CLI 不支持 `@路径` 文件导入**：
   - `Claude Code` 原生支持 `@/绝对路径/common-core.md`；
   - `Antigravity CLI` 原生支持 `@[标签](/绝对路径/common-core.md)`；
   - **`Codex CLI` 不会展开 `@路径`**（会把 `@/...` 原样当普通字符串喂给模型）。
   因此本工具对 Claude / Antigravity 自动写入动态家目录 `@导入`，对 Codex 自动将 `common-core.md` **静态编译内联**进 `~/.codex/AGENTS.md`，新开会话零额外 `Read` 工具开销。

## 二、30 秒一键安装（支持 macOS / Linux / Windows，Python >= 3.9）

解压后在目录内运行：

```sh
# 1. 先预览将写入的路径与行数（不改任何文件）
python3 sync_agent_context.py --dry-run

# 2. 正式安装并同步三端（自动备份你原有的 CLAUDE.md / AGENTS.md / GEMINI.md）
python3 sync_agent_context.py --sync

# 3. 随时校验三端同步一致性与行数预算
python3 sync_agent_context.py --check
```

## 三、日常如何修改自己的规则？

安装完成后，唯一维护源在 `~/.agents/rules/`：

- `~/.agents/rules/common-core.md`：三端共性规则（回复末尾自省提示、四段式进度汇报、Goal 防空转熔断与磁盘底线、多 Agent 防乱五铁律、项目级软链约定）
- `~/.agents/rules/claude-extra.md`：仅对 Claude Code 生效的补充规则
- `~/.agents/rules/codex-extra.md`：仅对 Codex CLI 生效的补充规则
- `~/.agents/rules/agy-extra.md`：仅对 Antigravity CLI 生效的补充规则（禁谄媚、过程播报、绝对路径、Plan 全文、Unicode 线框表）

每次编辑完 `~/.agents/rules/*.md` 后，执行一次：

```sh
~/.local/bin/sync-agent-context --sync
```

## 四、一键无损回滚

每次 `--sync` 若检测到已有配置文件，都会自动备份到 `~/.local/state/agent-context-backups/<时间戳>/`：

```sh
python3 sync_agent_context.py --rollback <备份时间戳或完整目录路径>
```
