# Benchmark 盘点

**适用场景**。比较数据集、评测任务、指标、split 和访问条件。

**维度草案**。任务能力、数据形态、评测协议三个维度各用 3 个词。按用户硬约束确认是否填写过滤字段，其余保留并标注。

**来源组合**。优先 `hf_datasets`，需要公开 Kaggle 数据时选 `kaggle_datasets`。OpenML 为兼容来源；赛题和实时榜单需说明未覆盖。见[数据集能力](../capabilities/dataset_search.md)。

**停止条件**。已覆盖约定任务和日期窗口，或新增相关项饱和。许可未知或缺日期超过 30% 时先确认是否可据此下结论。

**报告结构**。沿用[报告模板](../../assets/report-template.md)，区分 dataset、benchmark-like、任务；列表比较 split、模态、指标、可访问性、许可和风险。
