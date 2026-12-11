# 数据集与评测检索

已接入 Hugging Face Datasets 和公开 Kaggle Datasets。OpenML 保留兼容，默认不纳入新 plan。
支持数据集、benchmark-like 数据集及 OpenML task。实时 leaderboard、私有数据和状态化追踪不在此能力范围内。赛题检索请使用[竞赛能力](competition_search.md)。
模板见[数据集](../../assets/plan-dataset.yaml)与[benchmark-only](../../assets/plan-dataset-benchmark.yaml)。

## 采集与筛选差异

- 每维度 × 来源 × 检索词独立查询。HF 使用原词，不拼 OR；达列表上限写缺口。Kaggle 分页最多 5 页/词，公开接口 401/403 记来源失败。
- 默认每来源保留 Top 30。HF/Kaggle 统一富化 Top 10；OpenML 必需详情最多 30，任务最多 5 条/数据集。富化选择持久化供恢复。
- HF_TOKEN 可选；无 token 可查公开元数据，gated 无 README 时标明。OpenML 名称匹配召回有限；412 按来源失败记录。PwC 数据集 API 已退役。
- `paper_id` 是候选 ID。按来源和 source_id 合并，跨源仅在 DOI/URL 完全一致时标别名；OpenML task 用 task_id。
- 从 `title`、描述 `abstract` 或实际 README/card 摘录 `content_excerpt` 引用连续原文。OpenML task 的文字证据可来自父数据集，结构化评测指标另列。
- 最后更新时间缺失时保留并标注，上传日期不替代更新时间。License 保留原值，已知值可归一化；明确 allowlist 时 unknown 会被排除并计数。Public 是访问声明。
- 任务、语言、模态只有明确指定时才填过滤字段；结构化元数据缺失时标注。HF 的 paperswithcode_id 或 task_ids 加 test split 可标 benchmark-like；Kaggle 关键词只是线索。

## 报告

列任务、模态、语言、规模、split、访问条件、license、最后更新、热度与匹配证据。区分 dataset、benchmark-like、OpenML task；评测任务按实际 measure/procedure 描述。
默认 Top 10–15 逐项分析，其余总览。热度只在来源内比较。披露富化、未知日期/许可、数据访问与实时榜单范围。
