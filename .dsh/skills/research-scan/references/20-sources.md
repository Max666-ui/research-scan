# 如何选来源

[注册表](../assets/sources.registry.yaml)只列可执行来源。用 `sources --implemented` 查看最新清单，按能力可加 `--capability paper_search`。用 `check-config --sources arxiv cvpr openalex` 一次检查本次所需变量。详见[配置入口](../README.md#开始前准备)。

| 目标 | 免 Token 的入口 | 需要配置的入口 |
| --- | --- | --- |
| [论文](capabilities/paper_search.md) | arxiv、semantic_scholar、openreview、hf_daily_papers、cvpr、iccv、eccv、aaai、neurips、acl、icml、ijcai | openalex |
| [数据集](capabilities/dataset_search.md) | hf_datasets、kaggle_datasets、openml（按已知名称查） | HF_TOKEN 可选 |
| [开源项目](capabilities/github_tracking.md) | github_search | GITHUB_TOKEN 用于 README 和 release |
| [官方发布](capabilities/web_tracking.md) | anthropic_sitemap、deepmind_blog、google_research_blog、qwen_blog、bytedance_seed、meituan_tech、openai_news、msr_blog | 无 |
| [竞赛](capabilities/competition_search.md) | 无 | kaggle_competitions |

## 2026-12-13 抽查记录

- 八个会议均抽查了最近一届的目录。会议和普通索引共用日期范围。目录可解析不保证每篇论文详情可用。
- OpenReview、HF Daily、GitHub、HF Datasets、Kaggle Datasets 和 OpenML 的样本查询成功。OpenML 用 iris 试查，泛主题召回有限。
- 六个网页入口返回可解析列表或站点地图。openai_news 超时，msr_blog 在 TLS 连接时失败，均标为 unverified，可按需重新探测。
- Semantic Scholar 批量检索匿名访问成功。arXiv 和未带密钥的 OpenAlex 遇到 429，Kaggle 竞赛匿名访问返回 401。限流、访问失败和零结果分开处理。
- [AIcrowd 接口说明](https://api.aicrowd.com/swagger.json)的 /challenges/ 只声明单个 Challenge，无法确认支持分页列表，暂不用于新计划。未实现的入口移到[路线图](roadmap.md)。
