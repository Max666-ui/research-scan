---
name: research-scan
description: 检索论文与会议、数据集和 benchmark、公开竞赛、GitHub 仓库、技术博客与官方发布。用于研究调研、工程选型、跟踪进展或恢复已有检索，输出可复核的中文报告。
---
# research-scan

在用户项目目录运行命令，令 `SCAN` 指向本 Skill 的 `scripts/run.py` 绝对路径。助手负责规划、语义筛选与写作，脚本负责采集、冻结和校验。已有 run 先查 `status --run-id <id>`，无需重新规划。

## 首轮先看能否开始

根据用户点名的来源和任务选择入口。没有指定来源时，优先组合互补的公开来源。需要扩展时用 `sources --implemented` 查看已配置的索引。跨能力分计划，凭据一起检查。

| 目标 | 能力与模板 | 选择依据 |
| --- | --- | --- |
| 论文、会议 | [paper_search](assets/plan-paper.yaml) | arxiv、openreview 和相关会议共用日期。HF Daily 只做发现。OpenAlex 需要密钥，Semantic Scholar 可匿名检索 |
| 数据集、评测 | [dataset_search](assets/plan-dataset.yaml) | hf_datasets、kaggle_datasets。已知数据集名可查 openml。[仅 benchmark](assets/plan-dataset-benchmark.yaml) |
| 工程实现 | [github_tracking](assets/plan-github.yaml) | github_search 公开搜索，读取 README 和 release 需要 GITHUB_TOKEN |
| 官方发布、博客 | [web_tracking](assets/plan-web.yaml) | 选相关 RSS 或 sitemap，覆盖中英文机构时加入对应语言的术语 |
| 公开挑战赛 | [competition_search](assets/plan-competition.yaml) | kaggle_competitions 需要 Kaggle 用户名与 Legacy key |

先执行一次离线检查，替换示例中的来源。只读取命令结果，不打开用户的密钥文件。

```bash
python "$SCAN" --json check-config --sources arxiv cvpr openalex
```

**发现必填项缺失就结束本轮。** 在一条最终回复中列出全部受影响的来源、缺失变量名、`env_file` 位置和 [申请入口](README.md#开始前准备)，说明可用替代与覆盖差异。让用户在本地配置后发「继续」，或指定只用可用来源。不要索取密钥、发等待式提问、轮询、联网或创建 run。下一轮复用原需求重新检查。用户明确要求的富化依赖缺失时同样处理。仅缺可选凭据时说明影响并继续。用户已明确允许跳过缺配置来源时，按授权范围执行并披露。

## 从问题到报告

1. **确定范围。** 需求明确就直接执行，用户要求预览或歧义会改变结论时才提问。把相对日期换成含首尾的绝对日期。按实际问题设置维度，每维写清纳入与排除标准，补齐术语别名、缩写或同义词。仅用用户明确的硬约束做过滤。按[字段表](references/10-plan-schema.md)修改模板，保存到工作目录的 `.research-assistant/plans/`。
2. **校验和采集。** 先 `plan-check`。来源多、词宽或访问状态未知时用 `probe` 抽样。只查某届如 CVPR 2026 时用 `sources: [cvpr]` 加该年日期窗，混查按用户日期加入 arxiv 等。主会日期、投稿日和出版日分别标注。见[论文说明](references/capabilities/paper_search.md)。运行 `collect`，记录 run_id。未经授权不缩减指定来源或放宽条件。
3. **核对证据。** 用 brief 定位，shortlist 或 full 查正文。按[筛选契约](references/00-contract.md)逐条提交判断。引文从冻结的一个允许字段连续复制，最多 240 字符。仅有标题就标「仅标题证据」。按 DOI、arXiv ID、标题和链接核对跨来源及工作目录中的重复项，保留各来源链接。
4. **检查覆盖再交付。** 对照每个维度、来源和日期检查 manifest、review 和截断项。漏掉同义词时，在原范围和预算内只补查缺口。分别说明零召回、筛选淘汰、日期待核验、来源失败与预算截断。按[报告模板](assets/report-template.md)先给结论和证据，再列局限。通过 `report-lint` 后交付摘要、报告路径与 run_id。

## 命令速查

以下变量分别指计划文件、采集返回的 ID 和工作目录中的输出目录。视图文件放在状态目录外。

```bash
python "$SCAN" --json plan-check --plan "$PLAN"
python "$SCAN" --json probe --plan "$PLAN"
python "$SCAN" --json collect --plan "$PLAN"
python "$SCAN" --json export --run-id "$ID" --view brief --out "$OUT/brief.jsonl"
python "$SCAN" --json shortlist --run-id "$ID" --ids "$OUT/ids.txt" --out "$OUT/shortlist.jsonl"
python "$SCAN" --json screen --run-id "$ID" --results "$OUT/results.jsonl"
python "$SCAN" --json report-lint --run-id "$ID" --report "$OUT/report.md"
```

中断且仍为 collecting 时用 `resume <id>`。已冻结的部分结果可继续筛选。预算耗尽或用户叫停就停止采集。401/403 时给出配置或权限修复方式并结束本轮，429 和临时网络错误记录为覆盖缺口。详见[排错](references/troubleshooting.md)、[来源表](references/20-sources.md)和[能力边界](references/roadmap.md)。
