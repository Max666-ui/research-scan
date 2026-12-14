# 竞赛检索

`competition_search` 用 [Kaggle 计划](../../assets/plan-competition.yaml) 检索公开赛题。先运行 `check-config --sources kaggle_competitions`，缺少 `KAGGLE_USERNAME` 或 `KAGGLE_KEY` 时一次告知并结束本轮。使用 Legacy 凭据进行 Basic Auth，带凭据的线上验证仍待完成。

## 范围与冻结

- 材料为 `[competition]`，`tracking.enabled` 须为 `false`。范围字段包括 `sources`、`timezone`、`from`、`to`、`include_ended`、`max_results_per_source` 和通用 `budget`。[Plan v2](../10-plan-schema.md)
- `from/to` 成对填写时按截止日期筛选，含首尾。省略两者时无固定日期窗口。`include_ended` 默认 `false`，排除已知截止日期早于运行日期的比赛。
- 冻结时按所选时区的运行日期确定状态。未来截止为 `upcoming`，当天截止为 `active`，已经过去为 `ended`。截止日期缺失或无效时标记 `unknown`，通过其他检查的候选保留并在 `review.jsonl` 记录 `deadline_unknown`。
- 每来源一个采集任务。候选按来源和来源 ID 归并，检索词命中数用于来源内排序，零命中仍可成为候选。每来源最多保留 `max_results_per_source` 条，默认 20。查看 manifest 的 `per_source`、`ended_filtered`、`deadline_unknown` 和 `collection_partial` 说明覆盖。

## 证据与报告

赛题详情 URL 提供题名和描述的出处。描述清洗后保存在 `abstract`，筛选引文来自 `title` 或 `abstract`。规则和数据链接用于复核。采集范围限于元数据、描述和链接，不下载数据文件、不提交比赛结果、不抓取榜单分数。

报告按 `active`、`upcoming`、`ended` 和 `unknown` 说明赛题状态。逐项列出题名、赛题任务、指标、奖励、截止日期、规则链接和数据链接。任务用赛题原文说明，缺失的指标、奖励、日期和链接标为未知，覆盖有缺口时列明受影响来源。
