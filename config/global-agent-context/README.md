# 三端 Agent 全局 Context Engineering 一键同步模板包（Claude Code · Codex · Antigravity · v1.2.0）

本模板包将 `Claude Code`、`Codex CLI`、`Antigravity CLI` 三家工具的**全局个人偏好与输出规范**收口到单一维护目录 `~/.agents/rules/`，一键同步到三端配置文件，自动保留并接回你原有的个人规则，安全处理 `dotfiles` 软链，并强制校验行数上限以防止注意力稀释（Context Rot）。

## 一、为什么不能直接把三端全局文件做成 `ln -s` 软链？

1. **各端有专属特性需要差异化配置**：例如 Antigravity（Gemini 系）需要专门压制情绪化吹捧、请求在对话中看到详细计划、强制画等宽 Unicode 线框表；而 Codex / Claude 有各自的终端与权限习惯，整文件软链会导致三端无法写各自特性。
2. **Codex CLI 不支持 `@路径` 文件导入**：
   - `Claude Code` 原生支持 `@/绝对路径/common-core.md`；
   - `Antigravity CLI` 原生支持 `@[标签](/绝对路径/common-core.md)`；
   - **`Codex CLI` 不会展开 `@路径`**（会把 `@/...` 原样当普通字符串喂给模型）。
   因此本工具对 Claude / Antigravity 自动写入动态家目录 `@导入`，对 Codex 自动将 `common-core.md` **静态编译内联**进 `~/.codex/AGENTS.md`，同步后需在各客户端分别检查加载效果。

规则写入和 `--check` 仅验证文件与编译结果，不代表客户端已自动加载；每端请用新会话验证一个共享行为和一个本端特有行为。此工具只生成 Markdown 规则，不安装磁盘拦截 Hook、定时任务或权限配置。

已有 `~/.agents/rules/` 时默认保留本机版本。升级先比对本包四份规则与本机副本，只合并需要的变化，再预览和同步，保留原副本便于恢复。项目进度与跨目录登记由项目自身的规则与确定性脚本维护。

## 二、安装（Python >= 3.9）

### macOS / Linux

```sh
# 1. 预览将写入的路径、软链解绑与原规则保留计划（不改任何文件）
python3 sync_agent_context.py --dry-run

# 2. 正式安装并同步三端（自动保留你原有的个人规则至 ~/.agents/rules/<端>-local.md）
python3 sync_agent_context.py --sync

# 3. 随时校验三端同步一致性与行数预算
python3 sync_agent_context.py --check
```

### Windows（PowerShell / CMD）

```powershell
# 1. 预览
py sync_agent_context.py --dry-run

# 2. 正式安装并同步（若无 py 启动器可改用 python）
py sync_agent_context.py --sync

# 3. 校验状态
py sync_agent_context.py --check
```

## 三、对已有配置与软链的安全保护机制

1. **绝不穿透污染 `dotfiles` 软链源**：若你原先把 `CLAUDE.md` / `AGENTS.md` / `GEMINI.md` 软链到了 `~/dotfiles/...`，`--sync` 会先记录软链指向并安全解绑（`unlink`），绝不覆盖你 `dotfiles` 里的原文件；`--rollback` 会原样恢复软链。
2. **原有个人规则自动接回不丢失**：首次安装时，若检测到已有未受管的 `CLAUDE.md` / `AGENTS.md` / `GEMINI.md`，会自动将其内容迁移至 `~/.agents/rules/claude-local.md`、`codex-local.md`、`gemini-local.md` 并在配置里保留入口（若确实不需要旧内容，可传 `--discard-existing`）。
3. **无变更零冗余备份**：重复执行 `--sync` 若内容已最新，直接秒退不制造多余备份目录。

## 四、日常维护与一键回滚

安装完成后，唯一维护源在 `~/.agents/rules/`（`common-core.md`、`claude-extra.md`、`codex-extra.md`、`agy-extra.md` 及可选的 `<端>-local.md`）。修改后重新同步：

```sh
# macOS / Linux
~/.local/bin/sync-agent-context --sync

# Windows PowerShell
py "$HOME\.local\bin\sync_agent_context.py" --sync
```

如需一键恢复三端全局入口文件的安装前状态（还原原软链、清理新创建的三端全局入口文件，同时保留 `~/.agents/rules/` 下的规则与编辑过的 `<端>-local.md` 防误丢）：

```sh
python3 sync_agent_context.py --rollback <备份时间戳或完整备份目录路径>
```
