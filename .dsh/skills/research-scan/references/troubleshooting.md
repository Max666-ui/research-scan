# 排错

| 情况 | 处理 |
| --- | --- |
| 找不到命令 | 使用 Skill 内 scripts/<能力>/run.py 的绝对路径；解释器需 Python 3.11+ 和 PyYAML；保持 cwd 为用户资料目录 |
| 缺 DeepSeek key | Python 不需要模型 key；若看到此错误，正在调用旧安装。检查命令位置和 --help |
| 缺 OpenAlex/S2 key | 在调用工作目录 .env 或环境变量配置索引 key；或者先与用户确认移除该来源。不要读取/输出 key 内容 |
| OpenReview 401/403/429 | 检查公开访问、权限和限流状态，记录来源缺口。用 status 区分已冻结和零分页失败，再决定重试方式 |
| OpenReview 命中评审或 count 非整数 | 评审、回复、决定按 invitation 和 venue 过滤。缺有效整数 count 或 notes 数组时报来源失败，查看 manifest 的查询问题 |
| HF Daily Papers 响应或日期异常 | 非数组时报来源失败。缺有效 paper.id 或题名的条目跳过并记录 note。缺日期的保留条目进 review，社区精选不代表日期窗的完整检索 |
| 来源 ID / 凭据不明 | 调用 `sources --capability <id> --implemented`。缺失密钥显示 configured:false。OpenML 只保留兼容 |
| plan-check 报错 | 根据 errors[].path 修正字段；warnings 不阻断，--strict 时会阻断 |
| `budget_exhausted` | 查看 `manifest.budget.reason` 和失败的查询。已冻结的候选可以筛选，零分页或补采时确认预算并使用新 run，报告披露缺口 |
| 使用 `--omit-source` | 在报告「缺口」列出 `manifest.omitted_sources` 的每个来源 ID，并说明影响 |
| not_implemented | GitHub watch 与状态化追踪未接入。竞赛计划须设置 `tracking.enabled: false`。选择 EvalAI 会返回 `source_not_implemented` |
| GitHub 403/429 配额 | 短等待最多 60 秒、一次重试；长等待明确失败。检查 run 状态和 GITHUB_TOKEN。已冻结时披露缺口并按需另建 run |
| 缺 GITHUB_TOKEN | 允许搜索，warning 提示降级为元数据榜单；在调用目录 .env 或环境变量配置，不输出凭据内容 |
| README 缺失/失败 | 404、空、超大、配额或单仓库错误仅记 note，readme_available=false；报告写明判断仅基于已有元数据 |
| GitHub 查询 422 | 检查 terms 与限定符，plan-check 预检 256 字符上限；不要自动改 stars、时间或搜索字段，确认新范围后创建新 run |
| GitHub watch 未接入 | P1 仅 discover；watch 仍返回 not_implemented，不能丢弃 repos/events 后静默改成 discover |
| incomplete_results/异常短页 | 自动冻结已有页并标记部分覆盖。报告披露短页或索引缺口 |
| PwC 302 / zenodo | PwC 数据集 API 已重定向到 HF Papers，不当数据集来源；改用已确认的 HF/Kaggle/OpenML。Zenodo 本次不做 |
| HF gated / 缺 HF_TOKEN | 公开元数据可检索；无 token 不获取 gated README，写 readme_available:false；不得伪造正文或输出凭据 |
| Kaggle Datasets 401/403 | 公开数据集接口无需认证。记录该来源失败，仍可冻结其他来源的已有分页 |
| 缺竞赛凭据 | 采集返回退出码 2，且不创建 run。按已选来源在调用目录 `.env` 或环境变量配置 `KAGGLE_USERNAME` 和 `KAGGLE_KEY`，或 `AICROWD_TOKEN` |
| Kaggle Competitions 401/403 | 检查 `KAGGLE_USERNAME` 与 `KAGGLE_KEY` 是否配对及账号权限。其他来源有可用分页时仍可冻结，报告写明竞赛覆盖缺口 |
| AIcrowd 401/403 | 检查 `AICROWD_TOKEN` 是否有效及具备访问权限。根据 run 状态决定恢复或另建 run，记录来源失败 |
| AIcrowd 响应结构错误 | 检查 manifest 中的来源问题并披露缺口。适配器要求数组或含数组的响应，公开 Swagger 将列表入口的成功响应描述为 `Challenge` 对象。[AIcrowd Swagger](https://api.aicrowd.com/swagger.json) |
| 竞赛缺截止日期 | 在 `review.jsonl` 查 `deadline_unknown`。通过其他检查的候选保留，报告将日期和状态标为未知 |
| 竞赛已结束而未保留 | 在 manifest 查 `ended_filtered`。如需纳入已结束比赛，确认 `include_ended: true` 和所需截止日期范围后另建 run |
| 来源 412 / API error | 名称过滤或请求被拒绝。根据 job issue 定位缺口，查看是否有已冻结分页 |
| 数组响应 / 无效 JSON | HF/Kaggle list 是数组；错误结构必须诊断，不能当空列表成功 |
| dataset capped / limit | HF 不做 cursor，Kaggle 分页有上限，OpenML 详情和 task 数受预算限制；查看 manifest.collection_partial/per_source/enrichment 和 notes，报告写覆盖缺口 |
| 数据集详情失败 | 单项 note，其他候选继续；OpenML 必需详情失败进 review，缺口不能靠上传日期、猜 license 或补描述修复 |
| 部分来源失败 | 有分页即冻结并进入筛选。零分页失败可用 resume。已冻结后补采用新 run，--allow-partial 为兼容参数 |
| 同一主机反复 429 | HTTP 内部重试耗尽后启动主机冷却，间隔 3/6/12/30 秒，最高 30 秒。该主机成功后重置 |
| sitemap 文章跳过或抓取失败 | 检查 manifest 的 robots、响应大小、文章失败和上限说明。如果全部文章请求失败，重试来源前确认栏目和页面是否仍可用 |
| RSS 无日期 | 保留条目并标记 date_unknown，写入 review。报告注明无法验证窗口归属 |
| 中断/退出码 130 | 检查点已保存；status 查看，collecting 用 resume；其他阶段由 DSH 补齐判断 |
| screen_incomplete | 已通过的行已保存；查看 pending/failed，只提交未完成项。退出码 2 不等于全部丢失 |
| 候选太多 | 用 `export --view brief` 粗筛，以 `shortlist --ids` 精读。待引用的片段从完整冻结记录复制 |
| shortlist 缺少 ID | 按 missing 修正 ID 文件。已找到的候选仍可输出到状态目录之外 |
| report-lint 拒绝未完成 run | 查看 pending/failed，先用 screen 补齐，再检查报告 |
| report-lint 报章节、证据或路径错误 | 按 errors 的 path 定位。补齐二级标题、逐字引文、实际覆盖计数或复现绝对路径 |
| 引文拒绝 | 复制一个原文字段中的连续逐字片段，不用省略号、不拼接、不翻译，不手填来源字段 |
| JSON 解析失败 | 全局 --json 放在子命令前；stdout 是一个 JSON 文档，进度在 stderr。不要把两者合并后解析 |
| 没有结果 | 区分来源失败、日期/书目待复核、检索零候选和筛选零命中；如需改范围先确认后开新 run |
| 旧数据库报错 | 使用新 --state-dir；旧资料由 DSH 按需阅读，不迁入历史排除库 |

## 探测判定

| verdict | 处理 |
| --- | --- |
| `over_broad` | 缩窄检索词或时间窗，再探测 |
| `dead` | 检查访问配置，确认后省略该来源或换源 |
| `rate_limited` | 稍后再探测 |
| `unreachable` | 检查工作环境的网络和来源可达性 |
| `skipped_budget` | 此格未探测，可调整探测请求数或时间预算 |
| `ok` | 可以推进计划确认；`hits: 0` 表示本次样本零召回，和来源失败分别披露 |
