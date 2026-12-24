# 接手一篇做了一半的论文

打开[首页](../00_研究总控台.md)看四个回答，再点[示例项目](../wiki/status/projects/demo-panel.md)和[名单](../reports/demo/family-panel.md)。甲家第一栏先是 A，后来是 B。A 仍在第二栏。乙家缺少编号，先保留疑问。三个家庭均为虚构。

## 1. 检查有没有新交付

在库根目录运行。示例适用 macOS 和 Linux，使用 Python 3.12 与 PyYAML。

```sh
python3 tools/research-progress.py
```

默认预览。示例初始状态应为 `issues: []`、`homepage_changed: false`。在临时副本的报告末尾加一句“已收到新名册，等待核对”，再次预览会看到待核问题，并给出本次内容的 `stamp`。单改文件时间不会触发。

## 2. 更新首页并保留问题

```sh
python3 tools/research-progress.py --write
```

首页会标出待核对，同时在 `.vault-meta/research-inbox/items/` 记录一份候选。核查前仍能看到上次的回答。重复执行不应新增同版候选。脚本每次只读配置里点名的报告和对应项目页，不查看聊天，也不设置定时任务。其他客户端下次需要读取同一库才能看到变化。

## 3. 核对报告，恢复可信状态

项目负责人对照来源，更新项目页的四行摘要、依据时间和核查日期。保留旧记录。示例中收到名册仍需检查乙家的编号。再次运行预览，复制该项目当次的 64 位 `stamp`。**仅在本人完成核对后**做以下操作，替换引号中的示意值。

```sh
python3 tools/research-progress.py --write --review demo-panel '核对后的完整指纹'
python3 tools/research-progress.py
python3 tools/wiki-lint.py --strict
```

复核命令会刷新首页。随后预览应恢复为无待核问题，首页内容稳定。确认记录只绑定本次报告和回答，无法验证执行者的身份或替代同行复核。历史候选保留，当前状态以最新预览为准。演练也可以直接运行 `python3 -m unittest discover -s tests -p 'test_progress*.py' -v`，仅在临时目录模拟变化。

## 接入自己的项目

在私有副本修改[配置](../config/research-progress.json)。配置键对应 `wiki/status/projects/<键>.md` 的文件名，`id` 对应 `project_id`。`watch` 列出相对库根目录的短报告路径。选择可重复核对、每份不超过 4,000,000 字节的普通文件。避免把个人路径、原始数据、备忘录或运行队列放进公开版本。

仿照示例保留 `maintenance_owner`、`checked_at`、`source_as_of`，把四行写在正文开头。首页会复制摘要，跨页面跳转宜用从库根起的 Wiki 链接。项目页下方单列报告入口，重新登记你自己的证据。新增项目后运行 `python3 tools/build-research-nav.py --write` 更新目录，再按上面三步操作。

## 遇到问题时

- 依据缺失或不可读就先修复报告路径。换成另一份报告后要重新阅读。
- 如果复核令牌已过期，重新预览并比对变化。脚本只在核对与写入所见内容一致时记录复核。
- 如果首页被手工改过，保留手工内容，确认 `<!-- research-progress:start -->` 与 `<!-- research-progress:end -->` 各出现一次且顺序正确。两者之间只放自动摘要。恢复标记后重跑第二步。
- 若决定撤销，先对比 `git diff`，只从上一个可信版本取回本人修改的项目页或配置，再刷新首页。原报告独立保留，结果发生变化时仍应出现待核提示。
