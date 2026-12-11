# 路线图

## 已完成的论文范围

- OpenReview 和 HF Daily Papers 可在 `paper_search` 中按需启用。CVF、ECVA、PMLR、ACL Anthology、NeurIPS Proceedings 的已接入年份通过会议 ID 与 `editions` 选择。[论文能力](capabilities/paper_search.md)

## 后续

下表项目留待后续，当前命令以[技能入口](../SKILL.md)为准。

| 项目 | 解决什么问题 | 计划契约 | 当前做法 |
| --- | --- | --- | --- |
| Web 扩展来源 | 扩大对模型卡、文档和博客的覆盖 | 接入 `hf_models`、`deepseek_docs`、`manus_blog`、`nvidia_blog`、`apple_ml` 等，分别验证访问与证据字段 | 先使用已接入的八个 RSS/sitemap 来源，披露剩余覆盖缺口 |
| LMArena | 获取公开榜单及评测口径 | 验证榜单入口、可用字段和更新时间 | 披露当前榜单覆盖缺口 |
| `dataset_status` | 区分公开、受限与失效数据集 | 保存状态、判断依据及时间 | 报告只引用已采集的访问状态，未知项标明 |
| `filters_mode` | 将保留并标注与硬过滤解耦 | 允许显式 `annotate` 或 `exclude` | 用户明确要排除时才填现有过滤字段 |
| GitHub watch / 状态化追踪 | 版本增量与游标 | 按目标保存已成功的游标，失败时保留旧值 | 查看[版本追踪](playbooks/version-tracking.md)，按确认范围更新快照 |
