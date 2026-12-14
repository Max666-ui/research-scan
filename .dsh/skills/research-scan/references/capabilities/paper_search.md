# 论文检索

已接入 paper。用[论文模板](../../assets/plan-paper.yaml)和[字段表](../10-plan-schema.md)准备用户确认的日期、届次及维度。

## 来源差异

- arXiv 用公开 Atom API；保持 3 秒请求间隔，窗口过大可能拆分。日期按 plan 时区换算，版本号归并。分类和领域词按计划执行。
- OpenAlex 需要 `OPENALEX_API_KEY`。[Semantic Scholar](https://webflow.semanticscholar.org/product/api) 批量接口可匿名检索，未配 `S2_API_KEY` 时共享限额。分页和游标可恢复。
- 已接入 CVPR、ICCV、ECCV、AAAI、NeurIPS、ACL、ICML、IJCAI 的部分目录。用 capabilities 查 `conference_years`；目录记录不保证实时可访问。
- 会议和其他来源共用 from/to，按主会日期相交选届，多数先按题名预筛，可能漏掉词只在摘要里的论文。ACL/AAAI 可利用目录摘要；待核验书目或精确日期见 review。
- DOI/arXiv ID 等相同则在同一 run 归并，各 origin 保留。题名相似与历史重复交给 DSH 判断。状态化追踪未接入。

## OpenReview

使用 `openreview` 查公开投稿记录。每个术语一个查询，每页最多 100 条，默认最多两页。按原始命中数推进 offset，触及上限时在 manifest 披露缺口。[OpenReview API v2](https://docs.openreview.net/reference/api-v2/openapi-definition)

- 只保留有 Submission 类 invitation 的主讨论记录，排除回复、评审、决定以及标为 submitted、rejected、withdrawn 的记录。此筛选保留符合条件的投稿元数据，录用状态仍需核对 venue 或官方决定。
- `openreview_venues` 按 venue 或 venueid 做不区分大小写的前缀匹配。可填 ICLR、NeurIPS、COLM、TMLR 等，空列表不限制。此来源只要求明确日期窗。
- 候选链接为 forum URL。保留 venue、venueid、可用的 PDF 链接、显式 DOI 和 arXiv ID。按时区转换 cdate，缺失时使用有效的 pdate 或 mdate，并标注实际日期依据。此日期不代表出版日。

## HF Daily Papers

`hf_daily_papers` 是社区精选发现层。同一 run 首次成功读取最多 100 条，规范化后的书目快照供各维度和续跑复用。按论文摘要和题名中的术语命中排序，零命中仍可进入候选。用 `hf_daily_limit` 控制每维度上限，并记录截断。[Hugging Face Daily Papers](https://huggingface.co/papers)

- 按发表日期筛窗口，缺失时可使用 Daily Papers 提交日期。有窗口却无法核实日期的条目进入 review。
- 使用规范化 arXiv ID 与 arXiv 结果归并，保留各 origin。报告可展示 `upvotes`，标明它是快照中的社区票数。
- 用论文原始摘要或 arXiv 核实正式引文。社区热度仅作发现线索。

CVF Open Access、ECVA、PMLR、ACL Anthology 与 NeurIPS Proceedings 分别通过已有的 cvpr/iccv、eccv、icml、acl、neurips 届次适配器读取。例如 `sources: [cvpr, arxiv]` 查询 2026 年 6 月即可同时查 CVPR 2026 与当月预印本。可选 `editions` 用于进一步限届。主会起止日期由 date 和 conference_end 标明，不能当作论文发表日。仅有年份的目录在窗口覆盖全年时纳入，否则进入 review。

## 证据与报告

筛选字段为 `title`、`abstract`，引用可追溯到相应来源。题名只能支持题名中出现的事实。
按维度列题名、作者、发表日期/年份与依据、venue、DOI/arXiv ID、URL、判断理由和校验通过的引文。
说明题名预筛和索引缺摘要造成的覆盖缺口，列待核验条目及已有资料路径。通用阶段见[契约](../00-contract.md)。
