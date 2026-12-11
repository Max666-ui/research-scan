---
name: research-scan
description: 用于找论文、数据集/benchmark、比赛、技术报告与工程博客、官网发布或 GitHub 项目，并按用户工作目录去重后写报告。论文检索支持 OpenReview 和 HF Daily Papers，另可执行 dataset_search、competition_search、github_tracking discover 和首批 web_tracking。
whenToUse: 用户提出研究检索、技术调研、竞品/工程扫描、benchmark 盘点或版本追踪需求，或要求恢复 research-scan 运行时使用。
---
# 研究检索与追踪

DSH 负责理解需求、规划、判断、按工作目录去重和写报告。Python 负责采集、检查点、候选视图和校验。

## 0. 路由（30 秒）

| 用户要什么 | capability | materials | 当前状态 | 凭据 |
| --- | --- | --- | --- | --- |
| 论文、预印本、会议/期刊 | `paper_search` | paper | 已接入 | OpenAlex/S2 选中时必填 |
| 数据集、benchmark、榜单 | `dataset_search` | dataset / benchmark | 已接入 | `HF_TOKEN` 可选 |
| 比赛、赛题数据、评测任务 | `competition_search` | competition | 已接入（Kaggle/AIcrowd） | Kaggle/AIcrowd 选中时必填 |
| 技术报告、system card、工程博客、官网发布 | `web_tracking` | report / article / announcement | 已接入（RSS/sitemap） | 无 |
| 高收藏仓库、release 变更 | `github_tracking` | repository / release | discover 已接入；watch 未接入 | `GITHUB_TOKEN` 可选 |

1. 一个 plan 只写一个能力。跨能力拆 plan，先确认执行顺序。
2. 维度描述技术问题。`blog`、`competition`、`technical report`、`official` 属于来源或材料。
3. 遇到未接入能力，说明缺口并列出当前可用能力。用户同意后才切换任务。

论文可按需选 OpenReview 或 HF Daily Papers，后者只用于发现。数据集端覆盖 benchmark 数据和评测任务，实时榜单未接入。GitHub discover 的 plan 用 repository，release 是快照富化字段。

## 1. 六步循环

1. **分类**。按路由表选一个 capability 和相应的 materials。
2. **起草维度**。先用 3 维 × 3 词做离线草案；确需扩展时，常用范围为 3–5 维 × 每维 3–5 词。criterion 写清入选、排除和证据依据。
3. **校验**。先离线 `plan-check`，再联网 `probe`（每格一次请求）。处理探测问题后再请用户确认。
4. **确认与冻结**。用表格展示维度、来源、时间/届次、材料、凭据配置、缺口和假设。确认后将 plan 存入 `.research-assistant/plans/` 并 `collect`，记下 run_id。
5. **筛选**。用 `export --view brief` 粗筛，再用 `shortlist` 读取选中的冻结原文。brief 只供定位，证据取自冻结原文字段。逐条以 `screen` 提交判断和不超过 240 字符的引文。
6. **报告**。筛选完成后按[报告模板](assets/report-template.md)撰写，执行 `report-lint`。按 errors 中的路径修正，校验通过后提供报告绝对路径。

## 2. 硬规则

1. 书目、URL、日期和引文来自冻结候选。抓取失败记为覆盖缺口。
2. 证据用能力指定的 `title`、`abstract` 或 `content_excerpt`，从一个字段复制连续原文。仅有标题时标注「仅标题证据」。
3. 每个维度围绕研究对象、技术机制或评测问题设置。渠道放在来源或材料。
4. 来源失败记为覆盖缺口。有分页就冻结并披露缺口，部分结果也可筛选。零分页失败或中断可用 `resume`，已冻结的范围如需补采另建 run。
5. 硬过滤只用于用户明确要求。modality/language/task 默认保留并标注。
6. 先用 3 维 × 3 词做 `plan-check`，确认需要后再扩。不要单独检索 `technical report`、`system card`、`benchmark` 等宽词。
7. 凭据取自调用目录 `.env` 或环境变量，只放请求 header。`capabilities` 和 `sources` 只显示是否配置，产物与日志不含密钥。
8. 未接入能力返回 `not_implemented`，不创建 run，也不将未覆盖写成零结果。
9. `probe` 只诊断，不写 run。遇 `over_broad` 或 `dead` 先修订草稿，需省略来源时确认 `--omit-source` 并在报告披露。

## 3. 停止 / 提问

**停**。预算用尽（`budget_exhausted`）、各维度均已覆盖，或用户叫停。复核时若连续两页新增相关项少于 5%，停止追加检索。
**问**。主题或范围有歧义、来源不可用且影响结论、unknown license 或缺日期各自超过 30%、要放宽 stars/日期或加来源、要合并三个以上能力。

## 4. 命令

```bash
python "<skill-dir>/scripts/run.py" --json capabilities
python "<skill-dir>/scripts/run.py" --json sources
python "<skill-dir>/scripts/run.py" --json plan-check --plan /abs/draft.yaml
python "<skill-dir>/scripts/run.py" --json probe --plan /abs/draft.yaml
python "<skill-dir>/scripts/run.py" --json collect --plan /abs/confirmed.yaml
python "<skill-dir>/scripts/run.py" --json export --run-id <id> --view brief --out /abs/brief.jsonl
python "<skill-dir>/scripts/run.py" --json shortlist --run-id <id> --ids /abs/ids.txt --out /abs/shortlist.jsonl
python "<skill-dir>/scripts/run.py" --json screen --run-id <id> --results /abs/results.jsonl
python "<skill-dir>/scripts/run.py" --json report-lint --run-id <id> --report /abs/report.md
python "<skill-dir>/scripts/run.py" --json status --run-id <id>
python "<skill-dir>/scripts/run.py" --json resume <id> [--allow-partial]
```

`--allow-partial` 是兼容参数。`export --view full` 提供完整候选，视图文件写在状态目录之外。

## 5. 文档地图

| 文件 | 什么时候读 |
| --- | --- |
| [契约](references/00-contract.md) | 查阶段、产物、退出码或筛选接口 |
| [Plan v2](references/10-plan-schema.md) | 写 plan 或改字段 |
| [来源表](references/20-sources.md) | 选来源或查凭据、覆盖状态 |
| [反模式](references/30-anti-patterns.md) | 规划首轮或排查重复采集 |
| [论文能力](references/capabilities/paper_search.md) | 选会议届次、写论文报告 |
| [数据集能力](references/capabilities/dataset_search.md) | 检查 benchmark 信号、license 和日期 |
| [GitHub 能力](references/capabilities/github_tracking.md) | 设 discover 阈值或识别 watch 缺口 |
| [网页资料能力](references/capabilities/web_tracking.md) | 选 RSS/sitemap 来源、窗口及网页证据 |
| [竞赛能力](references/capabilities/competition_search.md) | 选竞赛来源、配置凭据、解释截止日期与状态 |
| [论文扫描](references/playbooks/paper-scan.md) | 查论文与预印本 |
| [工程扫描](references/playbooks/engineering-scan.md) | 查实现、技术报告与工程博客 |
| [Benchmark 盘点](references/playbooks/benchmark-landscape.md) | 查数据集、任务和评测口径 |
| [版本追踪](references/playbooks/version-tracking.md) | 查 release/变更的当前替代做法 |
| [路线图](references/roadmap.md) | 查未接入能力与字段的替代动作 |
| [排错](references/troubleshooting.md) | 来源失败、命令错误或筛选未齐 |

## 6. 未接入

GitHub watch 和状态化追踪留待后续。
`web_tracking` 当前覆盖八个 RSS/sitemap 来源，HF Models、DeepSeek Docs 等其余来源留在路线图。未接入能力返回 `not_implemented`。
