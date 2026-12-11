# 来源注册表

[注册表](../assets/sources.registry.yaml)是清单的依据。`sources` 命令离线显示来源、状态和凭据是否已配置。状态是注册时的记录，实际覆盖以 run 为准。
`implemented: false` 仅供规划，不能在 plan 中选作可执行来源。标为 `legacy` 的 OpenML 默认不进入新 plan，保留旧计划和适配器兼容。
`--capability`、`--status` 和 `--implemented` 可以组合。筛选只作用于来源数组，计数和凭据状态覆盖整个注册表。

| ID | 来源 | capability | access | auth | status | implemented | priority | endpoint |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `arxiv` | arXiv | `paper_search` | api | none | verified_working | true | P0 | `https://export.arxiv.org/api/query` |
| `openreview` | OpenReview API v2 | `paper_search` | api | none | verified_working | true | P0 | `https://api2.openreview.net/notes/search` |
| `hf_daily_papers` | Hugging Face Daily Papers | `paper_search` | api | none | verified_working | true | P0 | `https://huggingface.co/api/daily_papers` |
| `openaccess_thecvf` | CVF Open Access | `paper_search` | html_list | none | verified_working | false | P0 | `https://openaccess.thecvf.com/menu` |
| `ecva_proceedings` | ECVA Proceedings | `paper_search` | html_list | none | verified_working | false | P1 | `https://www.ecva.net/papers.php` |
| `mlr_press` | PMLR（ICML / AISTATS 等） | `paper_search` | html_list | none | verified_working | false | P1 | `https://proceedings.mlr.press/` |
| `acl_anthology` | ACL Anthology | `paper_search` | html_list | none | verified_working | false | P1 | `https://aclanthology.org/` |
| `neurips_proceedings` | NeurIPS Proceedings | `paper_search` | html_list | none | verified_working | false | P1 | `https://proceedings.neurips.cc/` |
| `openalex` | OpenAlex | `paper_search` | api | api_key | requires_credential | true | P1 | `https://api.openalex.org/works` |
| `semantic_scholar` | Semantic Scholar Graph API | `paper_search` | api | api_key | requires_credential | true | P1 | `https://api.semanticscholar.org/graph/v1/paper/search` |
| `hf_datasets` | Hugging Face Datasets | `dataset_search` | api | none | verified_working | true | P0 | `https://huggingface.co/api/datasets` |
| `kaggle_datasets` | Kaggle Datasets | `dataset_search` | api | none | verified_working | true | P0 | `https://www.kaggle.com/api/v1/datasets/list` |
| `openml` | OpenML（legacy） | `dataset_search` | api | none | verified_blocked | true | P2 | `https://www.openml.org/api/v1/json/data/list` |
| `lmarena_hf` | LMArena Leaderboard（HF dataset） | `dataset_search` | api | none | verified_working | false | P1 | `https://huggingface.co/api/datasets/lmarena-ai/leaderboard-dataset/parquet/text/latest` |
| `github_search` | GitHub Search | `github_tracking` | api | api_key | verified_working | true | P0 | `https://api.github.com/search/repositories` |
| `github_releases` | GitHub Releases Atom | `github_tracking` | atom | none | verified_working | false | P1 | `https://github.com/{owner}/{repo}/releases.atom` |
| `github_org` | GitHub Organization | `github_tracking` | api | api_key | verified_working | false | P1 | `https://api.github.com/orgs/{org}/repos` |
| `hf_models` | Hugging Face Models（model card） | `web_tracking` | api | none | verified_working | false | P0 | `https://huggingface.co/api/models` |
| `openai_news` | OpenAI News | `web_tracking` | rss | none | verified_working | true | P0 | `https://openai.com/news/rss.xml` |
| `anthropic_sitemap` | Anthropic Research / Engineering | `web_tracking` | sitemap | none | verified_working | true | P0 | `https://www.anthropic.com/sitemap.xml` |
| `deepmind_blog` | Google DeepMind Blog | `web_tracking` | rss | none | verified_working | true | P0 | `https://deepmind.google/blog/rss.xml` |
| `google_research_blog` | Google Research Blog | `web_tracking` | rss | none | verified_working | true | P0 | `https://research.google/blog/rss/` |
| `msr_blog` | Microsoft Research Blog | `web_tracking` | rss | none | verified_working | true | P0 | `https://www.microsoft.com/en-us/research/feed/` |
| `nvidia_blog` | NVIDIA Technical Blog | `web_tracking` | atom | none | verified_working | false | P1 | `https://developer.nvidia.com/blog/feed/` |
| `apple_ml` | Apple Machine Learning Research | `web_tracking` | rss | none | verified_working | false | P1 | `https://machinelearning.apple.com/rss.xml` |
| `qwen_blog` | Qwen Blog | `web_tracking` | rss | none | verified_working | true | P0 | `https://qwenlm.github.io/blog/index.xml` |
| `deepseek_docs` | DeepSeek API Docs / Updates | `web_tracking` | sitemap | none | verified_working | false | P1 | `https://api-docs.deepseek.com/sitemap.xml` |
| `bytedance_seed` | ByteDance Seed | `web_tracking` | sitemap | none | verified_working | true | P0 | `https://seed.bytedance.com/sitemap.xml` |
| `manus_blog` | Manus Blog | `web_tracking` | html_list | none | verified_working | false | P1 | `https://manus.im/blog` |
| `meituan_tech` | 美团技术团队 | `web_tracking` | rss | none | verified_working | true | P0 | `https://tech.meituan.com/rss.xml` |
| `meta_engineering` | Meta Engineering | `web_tracking` | rss | none | verified_working | false | P1 | `https://engineering.fb.com/feed/` |
| `netflix_tech` | Netflix Tech Blog | `web_tracking` | rss | none | verified_working | false | P1 | `https://netflixtechblog.com/feed` |
| `cloudflare_blog` | Cloudflare Blog | `web_tracking` | rss | none | verified_working | false | P1 | `https://blog.cloudflare.com/rss/` |
| `aws_ml_blog` | AWS Machine Learning Blog | `web_tracking` | rss | none | verified_working | false | P1 | `https://aws.amazon.com/blogs/machine-learning/feed/` |
| `databricks_blog` | Databricks Blog | `web_tracking` | rss | none | verified_working | false | P1 | `https://www.databricks.com/feed` |
| `kaggle_competitions` | Kaggle Competitions | `competition_search` | api | basic | requires_credential | true | P1 | `https://www.kaggle.com/api/v1/competitions/list` |
| `aicrowd` | AIcrowd | `competition_search` | api | token | requires_credential | true | P1 | `https://api.aicrowd.com/challenges` |
| `evalai` | EvalAI | `competition_search` | api | token | requires_credential | false | P2 | `https://eval.ai/api/schema/` |

会议来源是既有目录例外。用 `capabilities` 的 `conference_years` 选择已接入会议和届次，见[论文能力](capabilities/paper_search.md)。
CVF Open Access 对应 cvpr/iccv，ECVA 对应 eccv，PMLR 对应 icml，ACL Anthology 对应 acl，NeurIPS Proceedings 对应 neurips。这五个注册表目录条目使用对应的会议 ID 与 `editions`。
OpenReview 用于发现公开投稿记录，HF Daily Papers 用于发现社区精选论文。两者都是外部来源，需要同时填写 `from/to`。
OpenAlex/S2 只有选中时才必填凭据。公开 Hugging Face / Kaggle 数据集与 GitHub 搜索可无凭据运行，富化限制见对应能力卡。
