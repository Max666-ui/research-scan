# Plan v2

模板见[论文](../assets/plan-paper.yaml)、[数据集](../assets/plan-dataset.yaml)、[GitHub](../assets/plan-github.yaml)。
模板按用户实际需求修改，范围不明确时再确认。另有[网页计划模板](../assets/plan-web.yaml)和[竞赛计划模板](../assets/plan-competition.yaml)。

## 通用字段

| 字段 | 规则 |
| --- | --- |
| version | 必填，整数 2 |
| capability | 必填，五个已注册 ID 之一，单 plan 单能力 |
| query | 保留用户原话，1–2000 字符 |
| materials | 默认 capability 的第一材料类型；须与能力匹配 |
| dimensions | 必填，1–8 项 |
| scope | 必填，含显式 sources，默认 timezone: Asia/Shanghai；不接受未知字段 |
| tracking | 默认 enabled: false、state_key: null、since: null、max_items_per_run: 200 |
| assumptions | 默认 []，最多 20 条非空字符串 |

每个维度：id 匹配 `[a-z][a-z0-9_]*` 且唯一；name 非空且归一化后唯一；criterion 10–500 字符；terms 1–20 项，每项最多 80 字符，归一化后非空且不重复。
超过五维/单维十二词、单个宽词、跨维重词、缺排除条件产生 warning。`plan-check --strict` 将 warning 升为错误。
未知字段、材料不匹配、错误来源、日期倒序等 errors 带精确路径，例如 `dimensions[0].terms[0]`。

### 可选采集预算

所有能力都可以在 `scope.budget` 传对象，键和值如下。省略对象或单个键时，采集使用对应默认值。

| 键 | 整数范围 | 默认值 | 用途 |
| --- | --- | --- | --- |
| `max_requests` | 1–1000 | 200 | 全部查询累计保存的页数，用于近似请求预算 |
| `max_pages_per_query` | 1–20 | 3 | 每个查询 job 可保存的最大页数 |
| `time_budget_s` | 30–7200 | 900 | 采集阶段的墙钟秒数 |

`plan-check` 会拒绝 `max_requests: true`、`max_pages_per_query: 0`、`time_budget_s: 10` 和未知键（如 `max_pages: 3`），错误路径指向 `scope.budget` 或对应键。`probe` 复用离线校验，自己的预算与宽词阈值通过命令行设置，沿用现有 Plan v2 字段。

## 来源与论文范围

- 来源 ID 来自[注册表](20-sources.md)，须匹配 capability。会议同样用注册表 ID，年份见 capabilities 的 conference_years。旧 ID `huggingface`、`kaggle`、`github` 仍可作为别名，不能和同来源的新 ID 同时选。
- `implemented: false` 的来源返回 `source_not_implemented`，错误定位到 `scope.sources[i]`；不创建 run。OpenML 标为 legacy，默认不加入新计划。
- paper_search 支持 arxiv/openalex/semantic_scholar/openreview/hf_daily_papers 与 cvpr/iccv/eccv/aaai/neurips/acl/icml/ijcai。统一用含首尾的 YYYY-MM-DD from/to。会议目录按主会日期重叠选届，只有年份且窗口未覆盖全年时列入待核验。可选 editions 如 [cvpr2025] 限定范围，须与日期相交。纯会议且每项均显式指定届次时可省略日期。arxiv_categories、domain_words 默认 []，无隐含领域限制。
- `openreview_venues` 最多 10 个前缀，每个 1–41 字符，以英文字母开头，允许英文字母、数字、空格、下划线与连字符。按 venue 或 venueid 不区分大小写匹配，空列表表示不限制。示例 `[ICLR, NeurIPS, COLM, TMLR]`。
- `hf_daily_limit` 为 1–200 的整数，默认 50，限制每维度的候选数。上游每次最多请求 100 条，增加此值不会增加上游请求。
- tracking.enabled 对论文、数据集、GitHub discover、网页和竞赛的可执行 plan 须为 false。启用追踪需稳定 state_key（英文、数字、下划线、短横线，1–100 字符）。since 可为 last_success 或 ISO 日期/时间；max_items_per_run 为 1–10000 的整数。
- 错误示例。选 cvpr 却未给日期或届次；paper_search 配 materials:[dataset]；terms:[memory, Memory]；tracking.enabled:"true"；`openreview_venues: [ICLR/2026]`；`hf_daily_limit: 0` 或 `201`。

## Dataset scope

[数据集示例](../assets/plan-dataset.yaml) 与 [benchmark-only 示例](../assets/plan-dataset-benchmark.yaml) 已接入；从用户需求生成主题，不默认为示例方向。

| 字段 | 规则 |
| --- | --- |
| materials | dataset/benchmark 的非空子集，默认 [dataset]；benchmark-only 只保留有信号的数据集和 OpenML task |
| sources | 显式非空，hf_datasets/kaggle_datasets/openml（legacy）；Papers with Code 已重定向不可用；不做 Zenodo |
| tasks/licenses/languages | 各 0–10 个非空字符串；未提供表示不限制，不推断用户语义范围 |
| modalities | 0–6 个，text/image/audio/video/tabular/multimodal |
| from/to | 可选但须同时提供有效 YYYY-MM-DD，from≤to；按最后更新时间，不是创建时间 |
| include_benchmarks | 布尔，默认 true；materials 包含 benchmark 时不能为 false |
| max_results_per_source | 1–100 整数，默认 30；是所有词合并、过滤后的每来源候选总量，含 OpenML tasks |
| enrich_top_per_source | 0–30 整数，默认 10；HF/Kaggle 按来源统一选取，持久化 ID 供恢复；OpenML 必需详情为 min(max_results_per_source,30) |
| sort | relevance/popular/updated，默认 relevance；只在来源内排序；OpenML 无热度则回退 relevance |
| tracking.enabled | 必须 false；true 返回 not_implemented，不创建追踪状态 |

每个 dimension × source × term 一个 job，HF 不拼 OR/引号查询。没有 from/to 时 progress window 使用 1970-01-01 至启动当日，仅显示，不硬过滤。日期未知保留候选并写 date_unknown/review；已知日期在窗外才排除。语言/模态/任务有结构化元数据才硬过滤，缺失只标注；OpenML English 等已知语言名归一化为 en 等代码，保留原值。

License 原值保留，已知映射归一化（MIT、Apache-2.0、CC0-1.0、CC-BY-4.0、public 等）。空 allowlist 保留 unknown；非空排除 unknown 并计数。Public 不表示商用许可。HF paperswithcode_id 或 task_ids+test split 可标 benchmark-like；Kaggle 关键字不独立标 benchmark；OpenML task 明确带任务元数据。

错误示例：sources:[papers_with_code]、sources:[zenodo]、max_results_per_source:true/101、enrich_top_per_source:31、sort:newest、只给 from、from>to、materials:[benchmark] 配 include_benchmarks:false。plan-check 不联网、不写状态。

## GitHub discover/watch

使用 [discover 模板](../assets/plan-github.yaml) 起草计划。watch 模式仍返回 `not_implemented`。

| 字段 | discover 规则 |
| --- | --- |
| materials | 必须 `[repository]`；省略时按模式归一化 |
| min_stars | 显式非负整数；不能为布尔值；模板 1000 |
| pushed_within_days / pushed_after | 必须有一个：1–365000 整数天数，或 YYYY-MM-DD；两者非 null 时互斥 |
| created_within_days / created_after | 可选，同样互斥；null 表示不限制创建日期 |
| languages | 0–10 个非空语言字符串；每语言独立查询，避免 AND；不能含查询运算符 |
| topics | 0–10 个小写字母/数字/短横线 topic；AND 过滤 |
| search_in | name/description/topics/readme 的非空子集；默认前三项；readme 给 warning |
| max_results | 每查询 1–1000，默认 100 |
| enrich_top | 每查询第一页按 stars 最高的 0–50 个，默认 15；实际受 core 预算约束 |
| sort | stars/forks/updated，默认 stars；降序 |
| include_archived / include_forks | 布尔，默认 false；前者去掉 archived:false，后者加 fork:true |
| include_readme / include_releases | 布尔，默认 true；enrich_top=0 时无富化 |
| tracking.enabled | false；状态化 discover 未接入 |

绝对日期须有效且不得晚于运行时当前快照日。plan-check 只读校验，按维度×语言预渲染检查总查询长度 ≤256 字符；运行时冻结绝对日期到 job、queries.json 与 manifest.resolved_scope，resume 使用保存值。每个 term 双引号转义，维度内 OR，不加分组括号（实测会导致错误零结果）；每维度最多 6 个短语，避免超过 GitHub 的 5 个布尔运算符限制；固定 is:public 限定公开仓库。默认 search_in 可省略 in:；不会自动添加未确认同义词、负向词或放宽条件。

discover 禁止 repos/events/include_prereleases；watch 禁止 discover 专属字段（包括 min_stars、日期窗口、languages/topics、search_in、max_results、enrich_top、sort 和富化开关）。错误示例：min_stars: true、max_results: 1001、pushed_after 与 pushed_within_days 同时有值、search_in: [body]、discover 内 repos: []。

watch 必须 `[project_update]`、非空 repos（owner/repo）、非空 events（release/tag/commit/pull_request/issue），可选 include_prereleases 布尔值；tracking.enabled:true 与合法 state_key 必需。省略 mode 且有 repos 的旧 plan 保留 watch 语义，仍不采集。

## Web 一次性采集

- materials 为 report/article/announcement 的非空子集，按来源首个材料类型筛选。scope.sources 使用已接入的网页来源 ID。
- from/to 可省略，默认按 scope.timezone 取最近 90 天。显式日期必须成对填写，含首尾。
- languages 至多 10 个非空字符串。未提供语言的条目保留。max_items_per_source 为 1–200 的整数，默认 20。
- scope 仅接受 sources、timezone、from、to、languages、max_items_per_source。tracking.enabled 须为 false，true 返回 not_implemented。

## 竞赛范围

| 字段 | 规则 |
| --- | --- |
| `materials` | `[competition]`，省略时使用该默认值 |
| `scope.sources` | 显式非空，使用 `[kaggle_competitions]` |
| `scope.timezone` | 默认 `Asia/Shanghai`，用于确定运行日期 |
| `scope.from/to` | 可选；同时填写有效的 YYYY-MM-DD 且 from≤to 时，按截止日期取含首尾窗口。省略两者时无固定日期窗口 |
| `scope.include_ended` | 布尔，默认 `false`，排除已知截止日期早于运行日期的比赛 |
| `scope.max_results_per_source` | 整数 1–100，默认 20；布尔值无效 |
| `scope.budget` | 可选，使用通用采集预算 |
| `tracking.enabled` | 必须为 `false`；`true` 返回 `not_implemented` |

`scope` 仅接受表中列出的范围字段。截止日期未知的合格记录保留为候选，同时进入 review。错误示例包括 `include_ended: "true"`、`max_results_per_source: 0`、`max_results_per_source: 101`、`materials: [dataset]`、`tracking.enabled: true` 和只填写 `from`。

筛选结果接口、退出码与恢复见[执行与产物契约](00-contract.md)。
