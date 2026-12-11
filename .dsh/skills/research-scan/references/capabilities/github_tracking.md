# GitHub 项目发现与追踪

discover 已接入，按主题找公开仓库，可富化 README 与 release 快照。watch 和状态化 discover 未接入。
用 [discover 模板](../../assets/plan-github.yaml)确认 stars、推送和创建窗口、语言、主题和搜索字段。版本快照流程见[版本追踪](../playbooks/version-tracking.md)。

## 查询与覆盖差异

- discover 用 `materials: [repository]` 与 `tracking.enabled: false`。显式提供 min_stars 和一个推送窗口；相对日期在采集时转绝对日期，恢复不重算。
- 单维度最多 6 个短语，维度内 OR；每种语言独立查询，topics 为 AND。每查询最多 1000 条；incomplete_results 或配额失败写缺口。
- GITHUB_TOKEN 可选。无 token 可搜索，降级为元数据。README/release 富化以每查询第一页的 stars 降序取 `enrich_top`，还受 core 配额约束。
- 同 run 按 repo_id 归并，各来源和 README 证据位置保留；同名冲突进 review。缺失 README 记 `readme_available: false`。
- watch 的 repos 与 events 保留在草案中，不得转成 discover 后默默执行。

## 证据与报告

`title` 是 owner/repo，`abstract` 是 description，`content_excerpt` 是 README。嵌套 release 正文只作补充，不能提交为 screen 引文。
默认 Top 10 详析定位、技术栈、集成方式、维护与发布情况，其余进总览。stars/forks、license、最近推送和发布要带 snapshot_at。
披露富化和搜索覆盖缺口。「高收藏 + 近期活跃」的结论只覆盖筛选阈值和快照，不代表增长速度。
