# 跨目录自动登记、共享目录隔离与防饥饿查漏指南

当本地工作区同时推进多个项目（科研论文、行业简报、PPT/排版、工具运维）时，单纯靠人工记忆或全局 Hook 很容易漏记或误覆盖。本仓库通过确定性纯 Python 脚本 `tools/research-watch.py` 与 `tools/research-progress.py` 提供**“原主控正式交付登记 + 后台只读查漏兜底”**两层防漏闭环，**不新增全局 Hook、不调用 LLM、不读取聊天全文、不摄取微观个案或凭据**。

---

## 一、三项核心设计约束

1. **独占目录与共享目录彻底分离**
   - 独立项目子目录使用默认 `scope="exclusive"`，一次只归属一个项目，后台发现自动跳过已登记的独占根目录；
   - 多个任务混居同一文件夹（例如共享写作目录、共享运维目录）时，必须显式声明 `scope="shared"`，仅覆盖 `evidence` 明确列出的文件与受限文件名模式（`watch_patterns`，如 `HANDOFF_slides*.md`）；
   - 历史 `watch` 文件路径**只覆盖精确文件，绝不反推占用整棵目录**——在共享目录登记项目 A 后，同目录项目 B 的交接件仍会被后台完整发现。
2. **父目录顶层与日期前缀交接均可发现**
   - `discover-projects` 只检查路径、文件名、链接与大小元数据（不批量读正文），同时识别父目录顶层与子目录中的 `HANDOFF*`、`LESSONS_LEARNED*`、`THREE_WAY_CONSENSUS*`（含 `YYYY[-_]?MM[-_]?DD[-_]` 日期前缀的 `.md` 文件）；
   - 自动排除 `.bak` / `.lock` / 软链 / 硬链（`st_nlink != 1`）/ 超过 `4,000,000` 字节文件、微观个案扩展名与常见凭据文件名；显式提交登记或入队时再校验正文私钥头、凭据键值与个案字段。
3. **每父目录独立配额 + 浅层优先（防大目录饥饿）**
   - 每个获准父目录拥有独立扫描配额（默认 `20,000` 项，可通过 `per_parent_limit` / `parent_limits` 收窄），采用广度优先（先扫父目录顶层与直属子目录，再入下一层）；
   - 单个超大目录触顶时仅将该目录标为 `truncated: true` 并输出异常提示，**绝不饿死后续父目录**；
   - `discover-projects` 返回逐父目录明细 `by_parent`；定时刷新将其写入 `.vault-meta/research-inbox/discovery-status.json`（含 `last_success`），首页折叠区只渲染确定性摘要（不写动态时钟），保证无变更时 `homepage_changed: false`。

---

## 二、快速启用与验证步骤

### 1. 配置获准父目录白名单（仅在私有库生效）

复制示例模板 [`config/research-discovery.example.json`](../config/research-discovery.example.json) 为 `config/research-discovery.json` 并替换为本机真实绝对路径：

```json
{
  "parents": [
    "/path/to/workspace/research-projects",
    "/path/to/workspace/industry-briefs"
  ],
  "shared_parents": [
    "/path/to/workspace/shared-writing-and-slides",
    "/path/to/workspace/shared-ops-handoffs"
  ],
  "per_parent_limit": 20000
}
```

### 2. 只读查漏扫描（不改库、不自动立项）

```sh
python3 -B tools/research-watch.py discover-projects
```

输出为 JSON，包含 `examined`（总扫描项）、`candidates`（未覆盖线索组）、`by_parent`（逐父目录扫描量、顶层交接数、截断与错误）和 `errors`。

### 3. 原主控首次正式交付登记（默认预演，核对后 `--write`）

准备一份符合规格的 JSON（需包含原控制器签核的 `controller_receipt`、稳定 `key`/`id`、标题、`roots`、四问回答与 `evidence`；共享目录须加 `"scope": "shared"` 及可选 `"watch_patterns"`）：

```sh
# 1. 预演检查（只读）
python3 -B tools/research-watch.py register-project --spec /path/to/project-spec.json

# 2. 核对归属与内容无误后写入项目页、来源快照、配置与首页
python3 -B tools/research-watch.py register-project --spec /path/to/project-spec.json --write
```

- 同一交付重复执行返回 `result: "duplicate"`（零重复卡）；
- 未经原主控核验、身份冲突或双主控竞争同一项目/重叠文件时，拒绝覆盖并转入 `.vault-meta/research-inbox/items/` 候选队列（`registration_candidate`）；
- 登记完成后自动在锁外刷新首页并补齐 `wiki/index.md` 路由，避免锁嵌套死锁。

### 4. 日常证据入队与定时刷新

```sh
# 已登记项目追加收尾证据（不自动采纳为研究结论）
python3 -B tools/research-watch.py enqueue \
  --project example-family-panel \
  --source "stage-2-verification" \
  --evidence /path/to/verified-summary.md \
  --status candidate \
  --write

# 只读查看当前项目原件状态与首页是否一致
python3 -B tools/research-progress.py --current all

# 定时/手动刷新首页与分目录覆盖状态（macOS 可选参考 tools/launchd/com.example.research-progress.plist）
python3 -B tools/research-progress.py --scheduled
```

### 5. 运行跨领域回归测试（全在临时目录执行）

```sh
python3 -B -m unittest discover -s tests -p 'test_*consensus*.py' -v
python3 -B -m unittest discover -s tests -p 'test_crossdomain_09_pilots.py' -v
```
