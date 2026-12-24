<div align="center">

<img src="assets/logo.svg" alt="academic-llm-wiki 标志：页签、研究卡与核验勾" width="80">

# Academic LLM Wiki — 面向社科定量研究者的个人学术知识库架构

**本地学术知识库模板：Agent 把核实过的结论写成 Markdown 卡片，用 Obsidian 浏览，再由纯 Python 脚本在不调用大模型的情况下检查链接、属性与引文。**

**A local research-vault template for quantitative social scientists: agents keep verified findings as Markdown cards for Obsidian, and plain Python scripts check links, metadata and quotations without an LLM.**

[![Wiki Lint & Deterministic Checks](https://github.com/lzhs1995/academic-llm-wiki/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/lzhs1995/academic-llm-wiki/actions/workflows/ci.yml)
[![License MIT](https://img.shields.io/badge/license-MIT-39744b)](LICENSE)
![Obsidian 1.14+ for Bases](https://img.shields.io/badge/Obsidian-1.14%2B_for_Bases-7c3aed)
[![Agent entry: CLAUDE.md](https://img.shields.io/badge/agent_entry-CLAUDE.md-555)](CLAUDE.md)

[看视频](#demo) · [功能](#features) · [架构](#architecture) · [3 分钟上手](#start) · [不做什么](#boundaries) · [自检](#check) · [相关项目](#related-projects) · [更新日志](#changelog) · [引用](#citation) · [Star 历史](#star-history)

<img src="assets/hero.svg" alt="示意图：研究者在 Obsidian 打开 00_研究总控台.md，从 Bases 查看三张表；Agent 初选 3–6 张相关卡片，核对原文并补充摘要与互链；确定性脚本 wiki-lint.py、quote-check.py、source_registry.py 不调用 LLM，检查结构、引文和来源定位" width="900">

</div>

基于 Andrej Karpathy 提出的 **LLM Wiki** 思路搭建的本地学术研究知识库（Personal Research Vault）脚手架与确定性防幻觉工具链：

- **项目结构**：**Obsidian** 当 IDE（给人看的前端浏览视图），**Claude Code / Codex / WorkBuddy / Antigravity** 等 Agent 当程序员（负责读写与维护），**本地 Markdown 文件夹**当代码库（持续积累可复用的研究资产）。
- **人机关系**：**人**负责挑材料、提问题、做学术判断与最终拍板；**Agent** 负责在证据约束下摘要、互链、记账与自检。
- **运作逻辑**：让 Agent 把真实项目里**读过、踩过坑、核实过**的结论写成结构化卡片存下来；下次开新会话先读目录与卡片，卡片不够再回查原稿或原始代码。

<a id="demo"></a>

## 视频演示

<a href="https://www.youtube.com/watch?v=2HO0NvnPHAc"><img src="https://i.ytimg.com/vi/2HO0NvnPHAc/maxresdefault.jpg" alt="扫描书里的一句引文，怎样查回原页？" width="560"></a>
<br><sub>扫描书里的一句引文，怎样查回原页？（1:42）· 英文 / 繁体中文字幕</sub>

跟着示例从 OCR 第 29 行查回 PDF 第 4 页、书内第 2 页，核对数字和句点，再保存带来源版本的摘录。

<a id="features"></a>

## 功能

<p align="center"><img src="assets/features-overview.png" width="100%" alt="图 1。Obsidian 左侧摘录卡的第 29 行对应右侧扫描书的第 2 页。两处数字都是 17，maps 后都有英文句点。"></p>

图 1 在独立的 Obsidian 示例库中对照《Shelf Notes》的摘录卡和扫描页。左侧标出摘录、页码和来源版本（1–3），右侧标出标题、数字和标点（4–6）。转写第 29 行对应 PDF 第 4 页，也就是书内第 2 页。放大下方原句，核对数字 17 和 `maps` 后的英文句点。

这本四页扫描书是自制的 CC0 示例。图中为阅读方便重排了摘录卡。以下命令在提交 `79cab78` 上使用原始登记卡运行。

- **页码对照。** 扫描书前面常有不编号的封面和版本页。`--pdf-offset` 记下 PDF 页与书页之差：示例书 PDF 第 4 页印着书页 2，偏移量是 2。
- **扫描 PDF 按页入库。** [`tools/ingest-scanned-pdf.py`](tools/ingest-scanned-pdf.py) 只转 `--pages` 指定的页，默认每 32 页一块、两路并行交给 MinerU 识别，写成 `raw/books/<slug>.md`。转写前后核对原 PDF 的 SHA-256，原件变了就中止。
- **每页的页码锚点。** 转写文本每页开头一行注释，记 `pdf_page`、`book_page` 和识别到的 `ocr_page`。书页优先取 OCR 页码，识别不到时用偏移推算。示例里这行注释在第 22 行，原句在第 29 行。
- **按书页导出原页。** [`tools/verify-pdf-quote.py`](tools/verify-pdf-quote.py) 把书页加偏移换算成 PDF 页，用 Poppler 的 `pdftoppm` 导出 250 dpi PNG（默认存到 `.vault-meta/quote-renders/`），供人对照原页核字形和标点。
- **来源版本登记。** 入库时 [`tools/source_registry.py`](tools/source_registry.py) 为转写生成来源 ID 和版本号（来源与内容的 SHA-256），把内容存成 `.source-snapshots/` 下的不可变快照，并写入 `sources/manifest.json`。摘录卡在 `evidence` 里写 `source_id`、`version` 和 `locator`（如 `lines:29-29`）。
- **确定性引文检查。** [`tools/quote-check.py`](tools/quote-check.py) 按卡片声明的版本与定位取出快照文本，核对引文是否在其中。示例卡的结果是 `0 个问题 / 2 引用与证据项 / 1 页`。它只核文字、版本与定位，科学解释另行复核。

图里没有拍到的：

- [`tools/wiki-lint.py --strict`](tools/wiki-lint.py) 检查双链与锚点、卡片 YAML 契约和 `Bases/` 三张表的筛选条件，最后调用 `quote-check.py`。命令和输出见[自检](#check)与第四节。
- [`tools/research-commit.py`](tools/research-commit.py) 只提交列名的文件。它核对 `--expected-head`，在隔离索引里导出候选树并跑 `wiki-lint.py --strict`，文件和 HEAD 都没变才提交。
- [`tools/research-progress.py`](tools/research-progress.py) 对照 `config/research-progress.json` 跟踪在研项目四问（能用、还缺、接下来、待决定），支持 `--current` 只读查询原件、`--review` 原主控复核令牌与 `--scheduled` 定时刷新，并在首页渲染未登记线索折叠区。
- [`tools/research-watch.py`](tools/research-watch.py) 除按 `config/research-watch.json` 每日 10:00 检查 CHARLS、CFPS 官网变化外，还支持原主控正式交付登记（`register-project`，区分 `exclusive` 独占目录与 `shared` 共享目录受限模式）和只读跨目录查漏（`discover-projects`，支持父目录顶层与日期前缀交接、每父目录独立配额与浅层优先防饥饿、凭据/私钥/个案阻断）。`tools/launchd/` 提供 macOS 定时模板。
- [`tools/build-research-nav.py`](tools/build-research-nav.py) 按卡片 YAML 属性生成 `wiki/index.md`。

<a id="architecture"></a>

## 架构

<p align="center"><a href="assets/architecture.svg"><img src="assets/architecture.png" width="100%" alt="图 2：academic-llm-wiki 架构。左列是扫描入库：原始 PDF、ingest-scanned-pdf.py、MinerU、raw/books 转写文本，旁边是 verify-pdf-quote.py 原页导出；中列是 wiki/ 卡片、source_registry.py 和 sources/manifest.json 与 .source-snapshots/；右列是 quote-check.py、wiki-lint.py --strict 和 research-commit.py；底部是 research-watch.py 和 build-research-nav.py；顶部是 Obsidian 里的研究者与 Agent"></a></p>

图 2 按 `main` 上的源码绘制，每个方框都是仓库里的真实文件、脚本或外部程序。实线表示调用或写入，虚线表示读取或返回结果。

- **扫描入库（1 → 2 → 3 → 4）。** 入库程序读取原 PDF 的指定页，调用装在独立 venv 里的 MinerU（`mineru-kit parse`），把返回的页面 JSON 拼成带页码注释的 `raw/books/<slug>.md`。
- **来源登记（2 → 5 → 6）。** 入库程序把转写内容交给 `source_registry.publish_batch()`。登记表 `sources/manifest.json` 整份原子替换写入，内容另存为按来源 ID 与版本寻址的快照。
- **卡片与检查（7 → 9 → 5，10 → 9，11 → 10）。** Agent 把核实过的结论写成 `wiki/` 卡片。`quote-check.py` 读取卡片里的引文和 `evidence`，交给 `validate_evidence()` 从快照取出定位文本核对。`wiki-lint.py --strict` 检查整库后调用 `quote-check.py`，`research-commit.py` 在候选树上跑同一检查，通过才提交。
- **原页核验（1 → 8）。** 写直接引语前，`verify-pdf-quote.py` 从原 PDF 导出对应页的图片，由人对照字形和标点。
- **浏览、路由与巡检（12、13）。** 研究者在 Obsidian 里看卡片和 `Bases/` 表。`build-research-nav.py` 由卡片属性生成 Agent 开工先读的 `wiki/index.md`。`research-progress.py` 与 `research-watch.py` 独立运行：前者刷新首页四问与未登记查漏摘要，后者负责官网巡检、原主控交付登记和只读跨目录查漏（图 2 绘制的是原有核心链，新增进度与查漏闭环详见 [`docs/research-progress.md`](docs/research-progress.md) 与 [`docs/auto-deposit-and-discovery.md`](docs/auto-deposit-and-discovery.md)）。

---

## 一、实话实说：什么是“智商税”，什么是真有用？

围绕博士论文与多篇定量小论文（CFPS / CHARLS 等微观面板数据）实战折腾一轮后，最真实的体感是：

### ❌ 容易踩的“智商税”误区
1. **“所有历史草稿一股脑导入，自动长成第二大脑”**：几百份过程稿混在一起只会让过期判断污染定稿结论（Garbage in, garbage out）。
2. **迷恋炫酷的双链星系图**：图谱连线好看但对写论文几乎零帮助，真正有用的是结构化属性表（Obsidian Bases）和准确的原文定位。
3. **指望 AI 自动从旧局限里替你拍板新顶刊选题**：研究品味与可行性判断永远在人，知识库只能帮你**备料与排雷**。
4. **让大模型“自己写卡片、自己审自己”**：AI 极易把“统计不显著”顺嘴写成“排除了某机制”，或把“未核实的候选想法”写成“已完成定稿”——**校验必须移出大模型，交给确定性脚本**。

### ✅ 真正回本、高频见效的三件事
1. **个人文风与真实改稿语料沉淀**：把以前论文真实采纳的“修订版 vs 清洁定稿”前后对照、禁用词（如剔除 AI 常见的工程台账腔与政论口号腔）、变量术语红线、Word/Zotero 活域保护规则写成几页固定卡片，新开任何 Agent 润色都能大幅减少重复调教。
2. **代码与调查数据防坑经验复用**：做微观追踪面板（如 CHARLS / CFPS）时，半年前踩过的**跳答路由丢样本、跨波次子女名册槽位（Roster Slot）漂移、旧代码里“相对离散系数”不能直接当普通样本标准差**等细节，查卡即可精准预警；配合定时脚本每天早上 `10:00` 自动巡检 CHARLS / CFPS 官网页面变化并放入待办队列，及时提醒查新。
3. **跨 Agent 共享记忆（零复制粘贴切换）**：根目录维护唯一真源 `CLAUDE.md`，同目录 `AGENTS.md`（供 Codex / WorkBuddy 读取）与 `GEMINI.md`（供 Antigravity 读取）均通过软链接指向它，并在全局规则留好入口。任何一个 Agent 更新落盘了卡片，其他 Agent 下次读库拿到的就是最新研究共识与版本总账。

---

## 二、仓库目录结构

```text
academic-llm-wiki/
├── CLAUDE.md                        # 跨 Agent 唯一共同宪章（核心规则真源）
├── AGENTS.md -> CLAUDE.md           # Codex / WorkBuddy 等读取的同源软链
├── GEMINI.md -> CLAUDE.md           # Antigravity / Gemini CLI 读取的同源软链
├── 00_研究总控台.md                  # Obsidian 一屏总入口
├── Bases/                           # Obsidian 1.14+ 原生动态数据库表格视图
│   ├── 研究资产五维矩阵.base         # 论文五维矩阵 / 方法复用库 / 数据与变量字典
│   ├── 新增长点雷达.base             # 研究局限转化机会池（按 verifying / data_ready 分组）
│   └── 文风与术语规则.base           # 个人文风语料与常用 Prompt 视图
├── wiki/                            # Agent 编译维护的结构化知识卡（日常只读这里）
│   ├── index.md                     # 二级路由总表（硬上限 ≤ 200 行，防撑爆上下文）
│   ├── status/                      # 跨 Agent 研究人格共识 + 在研项目权威版本总账
│   ├── papers/                      # 已完成/在研论文五维画像卡
│   ├── methods/                     # 定量方法卡（含“可迁移”与“换数据必须重做”清单）
│   ├── datasets/                    # CFPS / CHARLS 等跨波次清洗与跳答防坑卡
│   ├── variables/                   # 核心构念与家内多维差异（均值/SD/性别差/长幼差）字典
│   ├── opportunities/               # 研究局限与新增长点候选卡（带 unlock_condition）
│   ├── style/                       # 个人文风宪法、真实采用语料对照、Word/Zotero 防坑铁律
│   └── prompts/                     # 高复用科研工作流口令模板
├── raw/                             # 只读原始证据/笔记快照层（禁止模型直接改写）
├── sources/manifest.json            # 来源 SHA-256 指纹与精确行号/记录定位注册表
├── .source-snapshots/               # 内容寻址不可变来源快照
├── skills/
│   ├── research-vault/SKILL.md      # 学术知识库读写与防幻觉规则技能包
│   └── scanned-pdf-to-markdown/     # 扫描版/纯图片 PDF 一句话免费离线转带页码 Markdown 技能包（Mac + Windows）
├── config/
│   ├── research-progress.json       # 在研项目与交付报告路径配置（默认含合成示例 demo-panel）
│   ├── research-discovery.example.json # 跨目录查漏白名单示例（标准目录 + 共享目录 + 独立配额）
│   ├── research-watch.json          # CHARLS / CFPS 官网每日 10:00 变更巡检配置
│   └── global-agent-context/        # 三端（Claude / Codex / Antigravity）全局规则单源编译与一键安装模板（v1.2.0）
├── reports/
│   └── demo/family-panel.md         # 合成演示报告（用于演练进度检测、复核令牌与首页刷新）
├── tools/                           # 零 AI 依赖的纯 Python 确定性校验与维护脚本
│   ├── wiki-lint.py                 # 全库体检：双链/锚点 + YAML 契约 + Bases 过滤 + 引文联检
│   ├── quote-check.py               # 逐字引文与来源版本一致性核验（防模型编造引文）
│   ├── source_registry.py           # 来源指纹登记与定位切片核对
│   ├── ingest-scanned-pdf.py        # 扫描版中英文 PDF 多进程 OCR 转双页码锚点 Markdown 并登记快照
│   ├── verify-pdf-quote.py          # 论文双引号直引前秒级导出原扫描 PDF 单页高清 PNG 供字形终核
│   ├── research-progress.py         # 在研项目四问进度刷新、只读原件查询（--current）与原主控复核（--review）
│   ├── research-watch.py            # 官网巡检 + 原主控登记（独占/共享目录）+ 防饥饿跨目录查漏（无 LLM）
│   ├── research-commit.py           # 多 Agent 并发安全的精确文件白名单 Git 提交器
│   ├── build-research-nav.py        # 从卡片属性自动同步 wiki/index.md 路由目录
│   └── launchd/                     # macOS 官网巡检与 300 秒进度刷新 LaunchAgent 模板
├── docs/
│   ├── research-progress.md                 # 在研项目四问追踪、复核令牌与恢复操作指南
│   ├── auto-deposit-and-discovery.md        # 跨目录自动登记、共享目录隔离与防饥饿查漏指南
│   ├── scanned-pdf-ocr-guide.md             # 8 款扫描 PDF 转 Markdown 工具真书实测横评与三步操作手册
│   └── global-context-engineering-guide.md  # 三端全局 Context Engineering 实战指南与四份展开版配置模板
└── tests/                           # 确定性工具链单元测试套件
```

Agent 入口：[CLAUDE.md](CLAUDE.md)（`AGENTS.md`、`GEMINI.md` 是指向它的软链接）、[research-vault 技能](skills/research-vault/SKILL.md)、[扫描 PDF 技能](skills/scanned-pdf-to-markdown/SKILL.md)。

---

<a id="start"></a>

## 三、3 分钟快速上手

**交给 agent**

> 把 https://github.com/lzhs1995/academic-llm-wiki 克隆到 ~/Documents/brain（该目录已存在就换一个新目录，不要覆盖），读其中的 CLAUDE.md 和 wiki/index.md，告诉我有哪些示范卡片、各记了什么，再在克隆目录建 `.venv` 装 pyyaml，用它跑一次 `.venv/bin/python tools/wiki-lint.py --strict` 给我看结果。

下面的命令适用于 macOS 和 Linux，假定克隆到 `~/Documents/brain`。该目录已存在时（例如你已有自己的知识库），换一个目录，并把后面命令和薄入口里的路径一起替换。

### 1. 克隆并用 Obsidian 打开
```bash
git clone https://github.com/lzhs1995/academic-llm-wiki.git ~/Documents/brain
cd ~/Documents/brain
python3 -m venv .venv && .venv/bin/python -m pip install pyyaml
.venv/bin/python tools/wiki-lint.py --strict
```
依赖只装进克隆目录的 `.venv`，不动系统 Python（Homebrew 等受管的 Python 会拒绝直接 `pip install`）。后文本机命令都用 `.venv/bin/python`。

打开 Obsidian → `Open folder as vault` → 选择 `~/Documents/brain`，点开 `00_研究总控台.md` 即可浏览示范卡片与 `Bases/` 动态表格。

### 2. 挂载跨 Agent 技能与全局入口（Claude Code / WorkBuddy / Codex / Antigravity）
```bash
# 将技能软链至各客户端技能目录（按你实际使用的工具选装）
mkdir -p ~/.agents/skills ~/.claude/skills ~/.gemini/skills
ln -sfn ~/Documents/brain/skills/research-vault ~/.agents/skills/research-vault
ln -sfn ~/Documents/brain/skills/research-vault ~/.claude/skills/research-vault
ln -sfn ~/Documents/brain/skills/research-vault ~/.gemini/skills/research-vault
ln -sfn ~/Documents/brain/skills/scanned-pdf-to-markdown ~/.agents/skills/scanned-pdf-to-markdown
ln -sfn ~/Documents/brain/skills/scanned-pdf-to-markdown ~/.claude/skills/scanned-pdf-to-markdown
ln -sfn ~/Documents/brain/skills/scanned-pdf-to-markdown ~/.gemini/skills/scanned-pdf-to-markdown
```
在你的全局规则文件（如 `~/.claude/CLAUDE.md`、`~/.codex/AGENTS.md`、`~/.gemini/GEMINI.md` 或 WorkBuddy 的全局指令设置）中加一行薄入口即可：
> `涉及论文选题、方法数据复用、文稿润色或研究进度更新时，先读 ~/Documents/brain/CLAUDE.md 与 ~/Documents/brain/wiki/index.md（按需点名读 3–6 张卡）。`

若希望一次性配齐 **Claude Code / Codex CLI / Antigravity CLI 三端全局 Context Engineering**（解决 Codex 不展开 `@路径` 导入、Antigravity 禁谄媚/请求在对话中给完整计划/画等宽线框表、Goal 防死循环熔断与四段式进度汇报，自动备份原有全局配置并支持一键回滚）：
```bash
# 一键编译同步至 ~/.claude/CLAUDE.md、~/.codex/AGENTS.md、~/.gemini/GEMINI.md
python3 ~/Documents/brain/config/global-agent-context/sync_agent_context.py --sync
```
👉 **完整设计原理与四份手工复制展开版模板见：[docs/global-context-engineering-guide.md](./docs/global-context-engineering-guide.md)**（独立工具包说明见 [config/global-agent-context/README.md](./config/global-agent-context/README.md)）。

### 3. （可选）启用每日早上 10:00 自动检查 CHARLS / CFPS 官网更新（macOS）
将 `tools/launchd/com.example.research-vault-watch.plist` 中的 `/ABSOLUTE/PATH/TO/brain` 替换为你的实际绝对路径，拷入 `~/Library/LaunchAgents/` 后加载。一旦官网页面发生更新，会自动写入 `.vault-meta/research-inbox/items/` 待办队列，下次开研究任务时提醒你查新。

### 4. 扫描版 / 纯图片 PDF 专著一句话入库（Mac & Windows 零成本本地转换）
针对内嵌文字层为 0 的中英文扫描版电子书或论文，挂载 `skills/scanned-pdf-to-markdown` 后，**无需去终端手敲长串命令**，直接在 Claude Code / Codex / WorkBuddy / Antigravity 对话中说一句话：
> `把 "/path/to/扫描版书.pdf" 转成带页码的 Markdown 存进 brain/raw/books/`

Agent 会自动按四步协议完成：
1. **首次使用时经你同意后安装本地免费模型**（`MinerU 4.2` 轻量 ONNX，`0` 元 API 费、`0` 大模型 Token，转换质量与所选 Agent 模型贵贱完全无关）；
2. **1 秒预估耗时**：短篇（≤1 分钟）直接出结果；长篇专著先报预估分钟数，获准后作为**后台子任务**执行，不阻塞当前对话；
3. **带双页码落盘 + 自动断点续传**：自动存入 `raw/books/<书名>.md`，每页保留 `PDF p.X | 原书 p.Y` 双页码锚点与表格/注文，每 25 页独立存档，中断重跑秒级续传；
4. **确定性自动验收并通知**：逐页核对 `1..N` 页无漏页后主动回报路径与耗时。
👉 **8 套工具横评 + Mac M5 Pro 与 Windows i7-1260P 轻薄本双真机实测速度/质量表见：[docs/scanned-pdf-ocr-guide.md](./docs/scanned-pdf-ocr-guide.md)**。

[视频演示：扫描书里的一句引文，怎样查回原页？](https://youtu.be/2HO0NvnPHAc)（1 分 42 秒，繁中／英文字幕）。跟着示例从 OCR 第 29 行查回 PDF 第 4 页、书内第 2 页，核对数字和句点，再保存带来源版本的摘录。

---

## 四、日常最低成本使用方式（接手未完成项目与自动查漏）

平时写论文、跑回归不用分心当“笔记管理员”，核心动作只有三步：

1. **先看首页四问与合成演示**：打开 [`00_研究总控台.md`](00_研究总控台.md) 与合成报告 [`reports/demo/family-panel.md`](reports/demo/family-panel.md)，可直接体验变动检测、复核令牌与首页刷新（详操作见 [`docs/research-progress.md`](docs/research-progress.md)）；跨项目目录查漏与共享目录登记见 [`docs/auto-deposit-and-discovery.md`](docs/auto-deposit-and-discovery.md)。
2. **阶段交付主动更新（或口令触发）**：完成阶段交付、发现实质阻碍或交接时，由原主控更新项目页与相关卡片（也可随时发送 `收尾，把这次确认的事实和新想法记进 brain`）。
3. **1 秒确定性自检与进度刷新**：
   ```bash
   cd ~/Documents/brain
   .venv/bin/python tools/research-progress.py
   .venv/bin/python tools/research-progress.py --current all
   .venv/bin/python tools/wiki-lint.py --strict
   ```
   示例输出：
   ```text
   BASE: 研究资产五维矩阵.base/论文五维全景矩阵: 1 matching cards (UI not checked)
   BASE: 研究资产五维矩阵.base/定量方法复用库: 1 matching cards (UI not checked)
   BASE: 研究资产五维矩阵.base/数据集与变量操作化字典: 2 matching cards (UI not checked)
   BASE: 新增长点雷达.base/全部新增长点雷达（按状态分组）: 1 matching cards (UI not checked)
   BASE: 新增长点雷达.base/数据与测量已核查（立项另行决定）: 0 matching cards (UI not checked)
   BASE: 新增长点雷达.base/待样本核查与新波次解锁: 1 matching cards (UI not checked)
   BASE: 文风与术语规则.base/个人文风、采用语料与排版经验: 1 matching cards (UI not checked)
   BASE: 文风与术语规则.base/科研高复用Prompt模板库: 1 matching cards (UI not checked)
   wiki-lint: 0 错误, 0 警告 | 活跃卡片 10 | 双链 51 | 本地链接 6
   quote-check: 0 个问题 / 20 引用与证据项 / 10 页；仅文本、版本与定位一致性，科学解释另行复核
   ```

---

<a id="boundaries"></a>

## 五、不做什么

- 不替你拍板选题。研究品味与可行性判断在人，知识库只帮你备料与排雷。
- 校验不交给大模型：`wiki-lint.py` 和 `quote-check.py` 是确定性脚本。`quote-check` 只核文本、版本与定位一致性，科学解释另行复核；Bases 检查按过滤条件统计匹配的卡片，不检查 Obsidian 界面（输出里的 `UI not checked`）。
- 每日官网巡检只把变化放进待办队列，不调用大模型；launchd 模板只适用于 macOS。
- 扫描 PDF 技能首次使用时，经你同意后才在本机安装 MinerU 和模型（约 1.4 GB 磁盘）。技能安装的 MinerU 4.x 采用 [MinerU Open Source License](https://github.com/opendatalab/MinerU/blob/mineru-4.4.0-released/LICENSE.md)（以 Apache-2.0 为基础，另附商用门槛和在线服务署名条款），不随本仓分发。
- `AGENTS.md`、`GEMINI.md` 只是指向 `CLAUDE.md` 的软链接；各客户端是否自动读取这些文件，本仓没有记录，以你所用客户端的实际加载为准。
- 跨目录发现（`discover-projects`）仅做只读元数据扫描，不自动立项、不读聊天全文、不安装全局 Hook；文件变化提示与登记入队均不等于研究结论采纳。
- 规划中的轻量跨工具现场反馈收件箱（dogfooding inbox）仍处于设计阶段，尚未在本仓实现。

<a id="check"></a>

## 六、自检

CI（`Wiki Lint & Deterministic Checks`）在 push 到 main 和 pull request 时运行，用 Python 3.12：

```bash
pip install pyyaml
python3 tools/wiki-lint.py --strict
python3 -m unittest discover -s tests -v
```

`wiki-lint.py --strict` 的输出见上一节的示例（`0 错误, 0 警告 | 活跃卡片 10 | 双链 51 | 本地链接 6`；`quote-check: 0 个问题 / 20 引用与证据项 / 10 页`）。单元测试覆盖引文核验、来源登记、扫描 PDF 转换、项目四问进度刷新、跨目录自动登记与共享目录隔离、防饥饿配额、敏感信息阻断、官网巡检、白名单提交和全局规则同步。下面是本机实测的运行结尾；用时随机器而变：

```text
Ran 173 tests in 19.334s

OK
```

---

## 七、参考与致谢

本架构在探索过程中参考并受益于以下优秀开源项目与理念：
- **Andrej Karpathy** 关于 *LLM Wiki*（Obsidian as IDE, LLM as programmer, Markdown wiki as codebase）的讨论
- [AgriciDaniel/claude-obsidian](https://github.com/AgriciDaniel/claude-obsidian) — 基于 Karpathy LLM Wiki 模式的 Claude Code + Obsidian 知识库工作流
- [obsidianmd/obsidian-skills](https://github.com/obsidianmd/obsidian-skills) — Obsidian 官方 Agent Skills（Markdown、Bases、Canvas 规范）
- [tobi/qmd](https://github.com/tobi/qmd) — 本地混合检索引擎（当卡片积累至百张以上规模时，可无缝接入做本地语义+关键词检索增强）

<a id="related-projects"></a>

## 相关项目

<p align="center"><a href="assets/related-projects.svg"><img src="assets/related-projects.png" width="100%" alt="图 3：academic-llm-wiki 与相关项目。MinerU 是扫描 PDF 路径的可选依赖，PyYAML 是运行依赖，claude-obsidian 是同类项目，obsidian-skills 是 Bases 写法参考；本仓不是 fork，没有复制这些项目的代码或文件"></a></p>

图 3 与下表的星数、许可证和最近提交于 2026-12-09 00:05（台北时间）用 GitHub API 查询，最近提交指默认分支最新提交的时间。本仓不是 fork（GitHub `fork` 字段为 false），没有复制下列项目的代码或文件。

| 项目 | 关系 | 许可证 | ★ / 最近提交 | 共同点 | 差异 |
| --- | --- | --- | --- | --- | --- |
| [opendatalab/MinerU](https://github.com/opendatalab/MinerU) | 可选运行依赖（扫描 PDF 路径） | MinerU Open Source License：Apache-2.0 加附加条款（GitHub 显示 NOASSERTION） | 84,886 / 2026-12-08 | 本仓调用它的 `mineru-kit parse` 做版面解析与 OCR | 本仓不改 MinerU，只在它的输出上加页码注释、来源登记和引文检查。扫描 PDF 技能在独立 venv 安装 `mineru>=4.2,<5` |
| [yaml/pyyaml](https://github.com/yaml/pyyaml) | 运行依赖 | MIT | 2,992 / 2026-11-20 | 检查脚本用 `yaml.safe_load` 读卡片的 YAML 头 | 只作解析库使用；CI 用 `pip install pyyaml` 安装 |
| [AgriciDaniel/claude-obsidian](https://github.com/AgriciDaniel/claude-obsidian) | 同类项目 | MIT | 17,030 / 2026-12-03 | 都按 Karpathy 的 LLM Wiki 思路，让 Agent 维护纯 Markdown 的 Obsidian 知识库；都有链接与元数据检查 | 它是 Claude Code 插件（15 个 skill、3 个只读 agent），写入由事务核心统一执行；PDF 只记元数据、哈希和大小，不抽取正文，README 写明它不是事实核查工具。本仓面向社科定量研究，重点是扫描书入库、来源版本登记和逐字引文核对 |
| [obsidianmd/obsidian-skills](https://github.com/obsidianmd/obsidian-skills) | 格式参考 | MIT | 57,333 / 2026-11-26 | `Bases/` 三个 `.base` 文件用同样的 `filters`、`views` 结构 | 它教 Agent 写 Obsidian Markdown、Bases 和 JSON Canvas。本仓只用 Bases 写法，`wiki-lint.py` 只核本仓用到的筛选条件，不检查界面 |

核对来源：[MinerU LICENSE.md](https://github.com/opendatalab/MinerU/blob/b43b76e09c1b8693fbad199e88f416e61324cfa0/LICENSE.md) · [MinerU pyproject.toml 的 mineru-kit 入口](https://github.com/opendatalab/MinerU/blob/b43b76e09c1b8693fbad199e88f416e61324cfa0/pyproject.toml#L124) · [PyYAML safe_load](https://github.com/yaml/pyyaml/blob/29d7735966c3dbb9043bb3975a372d12f3e2fe75/lib/yaml/__init__.py#L117) · [claude-obsidian README 的 PDF 说明](https://github.com/AgriciDaniel/claude-obsidian/blob/c4caf861f34bb53a6ee427b3722775e9a6122334/README.md#L266) 与[限制说明](https://github.com/AgriciDaniel/claude-obsidian/blob/c4caf861f34bb53a6ee427b3722775e9a6122334/README.md#L367) · [obsidian-bases SKILL.md](https://github.com/obsidianmd/obsidian-skills/blob/9c9560a870fd490b0e1a847f2c8401a50e2d931d/plugins/obsidian/skills/obsidian-bases/SKILL.md#L17) · 本仓 [tools/wiki_checks.py](tools/wiki_checks.py#L18) 与 [pdf2md.py](skills/scanned-pdf-to-markdown/scripts/pdf2md.py#L774)。

同作者的其他项目：

- [thesis-refiner](https://github.com/lzhs1995/thesis-refiner)：以证据追溯精炼实证论文，用 NotebookLM 审阅冻结的 PDF 并在本地核验。
- [officecli-word-revision](https://github.com/lzhs1995/officecli-word-revision)：学术 Word 修订、论文格式检查与 Zotero 域保留。
- [yang-ppt-framework](https://github.com/lzhs1995/yang-ppt-framework)：按文体给研究框架图定框数预算，再用 PowerPoint 原生「一框一线」落地的 agent 技能。
- [RUC-thesisdown](https://github.com/lzhs1995/RUC-thesisdown)：规划中的人大 bookdown 论文模板，尚无模板源码。

<a id="changelog"></a>

## 更新日志

| 版本 | 改动 | 发布日期 |
| --- | --- | --- |
| Unreleased（拟发布 `v0.2.0`） | 新增通用项目进度面板 `research-progress.py`（四问核验、`--current`/`--review`/`--scheduled`）、升级 `research-watch.py`（原主控自动登记、独占/共享目录隔离、顶层与日期前缀交接发现、每父目录独立配额与浅层优先、凭据与个案拦截）、新增合成示例 `demo-panel` 与 `global-agent-context` v1.2.0；全量测试增至 173/173。 | 待发布 |
| [global-agent-context-v1.1.0](https://github.com/lzhs1995/academic-llm-wiki/releases/tag/global-agent-context-v1.1.0) | 新增 9 项跨 agent 工程规则，加强交接与核验保护；随包测试 7/7、全库 100/100 通过。 | 2026-12-01 |
| [global-agent-context-v1.0.2](https://github.com/lzhs1995/academic-llm-wiki/releases/tag/global-agent-context-v1.0.2) | 迁入的相对导入改写为绝对路径，保留较长的既有本地规则；直接改生成文件时告警，回滚时保全已编辑的文件。 | 2026-12-01 |
| [global-agent-context-v1.0.1](https://github.com/lzhs1995/academic-llm-wiki/releases/tag/global-agent-context-v1.0.1) | 安装与回滚时保留既有软链和个人规则；改进重复同步与 Windows 说明。 | 2026-12-01 |
| [global-agent-context-v1.0.0](https://github.com/lzhs1995/academic-llm-wiki/releases/tag/global-agent-context-v1.0.0) | 发布三端全局规则编译工具、指南与模板，并加入确定性 CI 检查。 | 2026-12-01 |

完整记录见 [CHANGELOG.md](CHANGELOG.md)（英文）与 [Releases](https://github.com/lzhs1995/academic-llm-wiki/releases)。

<a id="citation"></a>

## 引用

如果 Academic LLM Wiki 对已发表的研究有帮助，请引用：

```text
Lu, R. (2026). Academic LLM Wiki (Version global-agent-context-v1.1.0) [Computer software]. https://github.com/lzhs1995/academic-llm-wiki
```

```bibtex
@software{Lu_Academic_LLM_Wiki_2026,
author = {Lu, Ruipeng},
license = {MIT},
month = dec,
title = {{Academic LLM Wiki}},
url = {https://github.com/lzhs1995/academic-llm-wiki},
version = {global-agent-context-v1.1.0},
year = {2026}
}
```

GitHub 仓库侧栏的「Cite this repository」按钮会根据 [CITATION.cff](CITATION.cff) 给出相同的 APA 与 BibTeX 条目。

<a id="star-history"></a>

## Star 历史

[![Star History Chart](https://api.star-history.com/svg?repos=lzhs1995/academic-llm-wiki&type=Date)](https://star-history.com/#lzhs1995/academic-llm-wiki&Date)

## License

[MIT](./LICENSE)。扫描 PDF 技能在本机安装的 MinerU 是外部依赖，遵循其自身许可（MinerU 4.x 为 MinerU Open Source License，以 Apache-2.0 为基础另附条款），不包含在本仓中。第三方组件与图片来源见 [NOTICE](NOTICE)。
