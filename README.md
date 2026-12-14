# research-scan

**把一个研究问题，变成有来源、有原文证据、能继续复核的中文调研报告。**

> **第一次用？可以不申请任何 Token。** 先用 arXiv、OpenReview、会议论文、公开数据集、GitHub 基础搜索或技术博客。[直接安装](#快速上手)
>
> 指定 **OpenAlex** 需 `OPENALEX_API_KEY`，**Kaggle 比赛**需 `KAGGLE_USERNAME` 和 `KAGGLE_KEY`。Semantic Scholar 可匿名检索，申请可选密钥可能需要等待审批。[申请与配置](#开始前准备)
>
> 助手首轮会一次列出本次缺少的必填项和本地配置路径，随后结束回复。配置好后发「继续」，也可以说「只查免 Token 来源」。**不要把密钥发到聊天里。**

research-scan 是供 DSH（DeepSeek harness，本地 AI 助手运行环境）使用的研究检索 Skill。你描述研究方向，助手拟定计划、收集一手资料，再按你的标准筛选、去重和写报告。Python 脚本负责采集、保存进度与检查引文，语义判断和报告由助手完成。

适合论文调研、数据集与 benchmark 盘点、开源项目选型、工程博客扫描和挑战赛发现。

```text
提出需求 → 离线检查配置 → 按需探测 → 采集资料
        → 筛选与原文校验 → 中文报告 + 可复核的本地文件
```

## 能做什么

| 你想找什么 | 能力 | 当前覆盖 |
| --- | --- | --- |
| 论文、预印本、会议论文 | `paper_search` | arXiv、OpenAlex、Semantic Scholar、OpenReview、HF Daily Papers，以及 CVPR、ICCV、ECCV、AAAI、NeurIPS、ACL、ICML、IJCAI 的已接入届次 |
| 数据集、benchmark | `dataset_search` | Hugging Face Datasets、Kaggle Datasets，兼容 OpenML |
| 公开开源项目 | `github_tracking discover` | GitHub 搜索，支持 stars、活跃时间筛选，以及 README、release 富化 |
| 技术报告、工程博客、官网发布 | `web_tracking` | OpenAI、Anthropic、DeepMind、Google Research、Microsoft Research、Qwen、ByteDance Seed、美团技术团队 |
| 公开挑战赛 | `competition_search` | Kaggle Competitions |

共 **5 个能力、26 个可选来源**，包含 8 个会议目录。OpenAI News 和 Microsoft Research 的最近一次连接未成功，默认示例暂不使用这两项。可用年份由 `capabilities` 返回。

- **明确范围**。把主题拆成技术维度，明确来源、时间窗和入选标准。
- **保留证据**。候选和原文冻结到本地，筛选引文可以定位到具体字段与来源。
- **保存进度**。采集中断可以恢复，部分来源失败时可继续处理已保存的资料。
- **控制成本**。探测宽词与坏源，限制分页和时长，在报告披露覆盖缺口。

## 开始前准备

需要 **Python 3.11+、PyYAML**。使用自然语言完成整个流程，还需要能够加载此 Skill 并执行本地命令的 DSH。模型由你的助手环境配置，Skill 的采集脚本只访问资料来源。

第一次建议从 **arXiv 或已接入的网页来源**开始，这两类可以免 Token 试用。其他来源的凭据要求见下表，选入计划前先配置。

| 来源 | 环境变量 | 是否需要提前配置 | 获取方式 |
| --- | --- | --- | --- |
| arXiv、OpenReview、HF Daily Papers、会议目录、网页来源 | 无 | 可直接使用，仍受来源访问限制 | — |
| OpenAlex | `OPENALEX_API_KEY` | 本 Skill 采集时必需 | 注册后在个人设置复制 API key。[官方说明](https://help.openalex.org/api/authentication/) |
| Semantic Scholar | `S2_API_KEY` | 可选，匿名查询共享额度 | 在 API 页面申请，获批后使用。[申请入口](https://www.semanticscholar.org/product/api) |
| GitHub | `GITHUB_TOKEN` | 可选，建议配置 | 在 GitHub 设置创建个人访问令牌，仅授予读取公开资料所需的权限。[官方说明](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens) |
| Hugging Face Datasets | `HF_TOKEN` | 可选 | 创建读取权限的 User Access Token，受限数据集还需账号已有访问权。[官方说明](https://huggingface.co/docs/hub/security-tokens) |
| Kaggle Datasets、OpenML | 无 | 公开元数据可直接检索 | — |
| Kaggle Competitions | `KAGGLE_USERNAME` 与 `KAGGLE_KEY` | 两个都必需 | 在 Kaggle 账户设置生成 Legacy API credentials，取 username 与 key。[认证说明](https://github.com/Kaggle/kaggle-cli/blob/main/skills/references/auth.md) |

GitHub 未配置 Token 时使用公开搜索元数据，并跳过 README 和 release 富化。Kaggle 竞赛适配器使用 username/key 的 Basic Auth。

## 快速上手

### 1. 下载并安装依赖

克隆本仓库，或在 GitHub 页面选择 **Code → Download ZIP** 后解压。以下命令在 macOS / Linux 终端运行。

```bash
git clone https://github.com/Max666-ui/research-scan.git research-scan
cd research-scan
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r .dsh/skills/research-scan/scripts/requirements.txt
```

Windows 可用 py -3 -m venv .venv 创建环境，在 PowerShell 运行 `.venv\Scripts\Activate.ps1`，再执行同一条依赖安装命令。

### 2. 把 Skill 放到你的研究项目中

将仓库中的 **.dsh/skills/research-scan/** 整个目录复制到目标项目的同名路径，也可安装到 ~/.dsh/skills/research-scan/。在 DSH 中打开该项目，并确保助手执行命令时使用已安装 PyYAML 的 Python 环境。

本仓库自身已包含项目级 Skill，可以直接在仓库目录体验。

### 3. 只配置本次需要的凭据（免 Token 可跳过）

只做公开搜索可直接跳到第 4 步。在**执行检索命令的工作目录**创建 `.env`。只填写本次要用的变量，可以从仓库根目录的 `.env.example` 复制。

```dotenv
# 例如，要获取 GitHub README 和 release
GITHUB_TOKEN=替换成你自己的令牌

# 例如，要检索 OpenAlex
OPENALEX_API_KEY=替换成你自己的密钥

# 仅检索 Kaggle 比赛时需要这两个变量
KAGGLE_USERNAME=你的Kaggle用户名
KAGGLE_KEY=你的Legacy_API_Key
```

也可以通过操作系统环境变量配置，同名环境变量优先于 `.env`。示例值需要替换后再用，真实 `.env` 应保留在本地。仓库的 `.gitignore` 已排除凭据和检索产物。

### 4. 确认能运行

在仓库根目录执行以下命令，只检查本地配置和能力列表。

```bash
python .dsh/skills/research-scan/scripts/run.py --json check-config --sources arxiv cvpr
python .dsh/skills/research-scan/scripts/run.py --json capabilities
python .dsh/skills/research-scan/scripts/run.py --json sources --implemented
```

把 `arxiv cvpr` 换成想查的来源，例如 `openalex semantic_scholar`。若 `missing` 有内容，按 `env_file` 给出的位置填好变量后重跑。`optional_missing` 不影响基础搜索。检查只确认变量是否填写，权限和额度要联网才能验证。`sources` 同时返回凭据配置状态，只显示是否已配置。

### 5. 对助手描述你的需求

例如把这段话发给 DSH。

> 使用 research-scan，调研最近三个月 agent 长期记忆相关论文。只用免 Token 的来源。最终按技术路线整理中文报告，附原文证据、来源链接和覆盖缺口。

也可以寻找高收藏、最近活跃的开源项目，或盘点某个方向的数据集和挑战赛。跨能力的任务会拆成多个计划，共用一次配置检查。

### 会议和其他论文一起查

> 用 research-scan 在 CVPR 和 arXiv 查 2026 年 6 月有关视觉智能体记忆的论文，合并同一工作的预印本与会议版。

只需一个计划。在论文模板中用以下范围替换 `scope`。如果只查 CVPR 2026，保留 `[cvpr]` 并把日期设为 2026 年全年。

```yaml
scope:
  sources: [cvpr, arxiv]
  from: '2026-06-01'
  to: '2026-06-30'
  timezone: Asia/Shanghai
```

会议按主会日期与窗口是否重叠选届，arXiv 按论文日期筛选。只有年份且无法确认在窗口内的条目进入待核验。旧计划可继续用 `editions` 限定届次。

### 完整扫描示例

```text
请用 research-scan 技能，帮我做一次「多角色智能体 Agent Loop（音视频侧）」的完整资料扫描。

目标：形成一份可指导选型/立项的资料地图，覆盖论文、技术报告与工程博客、开源项目、数据集/benchmark、比赛与评测任务；时间 2024-01-01 至今，中英文都看。

请按 5 个能力分别建 plan，不要合成一个 plan，建议顺序：
1）paper_search：arXiv + OpenReview + HF Daily Papers + CVPR/ICCV/ECCV/NeurIPS/ACL/ICML/AAAI 2024–2026；
2）web_tracking：OpenAI、Anthropic、Google DeepMind、Google Research、Microsoft Research、Qwen、ByteDance Seed、美团技术团队；
3）github_tracking discover：stars ≥ 1000，近 180 天有 push；
4）dataset_search：Hugging Face + Kaggle，dataset/benchmark；
5）competition_search：Kaggle Competitions，进行中和已结束都看。

建议维度（你可以调整，但先给我确认）：
- loop_architecture：多角色协作、规划-执行-评审、反思循环、工具调用循环；单轮提示或单模型能力提升不算。
- av_agent：以视频/音频/视听内容为主要输入或输出，并具备规划或工具调用行为；纯 ASR、纯视频描述、纯图像任务不算。
- memory_context：多模态记忆、长上下文、上下文工程、状态管理；只做普通 RAG 不算。
- evaluation：agent 评测、长视频/音视频交互评测、工具调用评测；只报静态准确率不算。
- engineering：agent harness、沙箱、编排运行时、工程实现；纯产品公告不算。

每个维度给 3–5 个英文检索词，criterion 写清「纳入、排除、证据依据」。先离线检查各来源配置，缺必填项时一次说明并结束回复。计划通过 plan-check 后，按需 probe；访问失败和零命中分别披露。

执行要求：
- 先检查我当前工作目录里已有的笔记、书目、旧报告，用于 duplicate_of；
- 每个 plan 先展示维度、来源、时间/届次、凭据、预算、假设，确认后再采集；
- 用 brief 粗筛、shortlist 精读，证据必须逐字来自冻结候选；
- 每个能力一份报告，最后加一份 00-overview 总览；每份报告都要通过 report-lint；
- 明确写覆盖缺口（限流、无 token、来源失败、题名预筛漏检），不要把「没抓到」写成「没有」；
- 不下载比赛数据，不抓公众号，不伪造链接、日期或证据；
- 预算：每个 plan max_requests 200、max_pages_per_query 3、time_budget_s 1800；不够再调。

输出：每份报告的绝对路径 + 一份总览。总览里给出 Top 推荐、三条技术路线对比、评测缺口和下一步建议。
```

## 想自己运行命令

以论文模板为例，从仓库根目录执行。先编辑 `my-plan.yaml` 中的主题、术语、入选标准、来源和日期，模板中的日期仅为示例。

```bash
cp .dsh/skills/research-scan/assets/plan-paper.yaml my-plan.yaml
python .dsh/skills/research-scan/scripts/run.py --json plan-check --plan my-plan.yaml
python .dsh/skills/research-scan/scripts/run.py --json probe --plan my-plan.yaml
# 检查诊断、确认范围后再采集
python .dsh/skills/research-scan/scripts/run.py --json collect --plan my-plan.yaml
```

采集输出包含 `run_id`，后续将下面的 `RUN_ID` 替换为该值。`screen` 所需的判断文件由助手依据完整候选编写，格式见执行契约。

```bash
python .dsh/skills/research-scan/scripts/run.py --json status --run-id RUN_ID
python .dsh/skills/research-scan/scripts/run.py --json export --run-id RUN_ID --view brief
python .dsh/skills/research-scan/scripts/run.py --json shortlist --run-id RUN_ID --ids /abs/ids.txt
python .dsh/skills/research-scan/scripts/run.py --json screen --run-id RUN_ID --results /abs/results.jsonl
python .dsh/skills/research-scan/scripts/run.py --json report-lint --run-id RUN_ID --report /abs/report.md
python .dsh/skills/research-scan/scripts/run.py --json resume RUN_ID
```

`plan-check` 离线校验，`probe` 联网抽样诊断。遇到 `over_broad` 或 `dead`，先修订计划或显式省略来源。采集中断后，处于 `collecting` 阶段的运行可用 `resume` 恢复。已冻结的运行若需补采，创建新 run。

## 会得到哪些文件

默认保存在调用目录的 .research-assistant/runs/<`run_id`>/ 下。

| 文件 | 用途 |
| --- | --- |
| plan.yaml、queries.json | 确认过的计划、实际查询和分页检查点 |
| manifest.json | 来源覆盖、失败项、预算、省略来源与统计 |
| candidates.jsonl | 冻结候选及完整证据字段 |
| screening.jsonl、review.jsonl | 筛选判断与待复核条目 |
| report.md | 助手完成筛选后撰写的中文报告，路径以实际交付为准 |

## 常见问题与当前限制

- **提示缺少 yaml**。在执行脚本的同一个 Python 环境中安装 `scripts/requirements.txt`。
- **配置 Token 后仍提示缺少凭据**。检查 `.env` 是否在当前工作目录，以及变量名是否与表格一致。
- **网络报错、401/403/429**。查看 `probe` 和 `manifest` 的诊断，核对凭据权限、来源可达性或稍后重试。
- **采到空结果或部分结果**。区分零召回、未知日期、来源失败和预算到限，报告会披露相应缺口。
- **预算是什么意思**。默认总计 200 页、每查询 3 页、900 秒，可在 `scope.budget` 调整。请求预算以保存页数近似，详情和重试会增加实际请求。
- **来源和范围**。GitHub watch、EvalAI、LMArena 及路线图中的网页扩展尚未接入。HF Daily Papers 是社区精选，会议目录只覆盖已接入届次。
- **竞赛接口**。Kaggle 使用模拟 HTTP 验收，带凭据的线上兼容性仍待验证。竞赛仅采集元数据、描述和链接。
- **使用其他助手**。可加载 `SKILL.md` 并运行脚本的助手可以参考接入，当前说明以 DSH 工作流为准。

## 文档与贡献

[Skill 工作流程](.dsh/skills/research-scan/SKILL.md) · [计划字段与模板](.dsh/skills/research-scan/references/10-plan-schema.md) · [筛选及产物契约](.dsh/skills/research-scan/references/00-contract.md) · [来源清单](.dsh/skills/research-scan/references/20-sources.md) · [排错](.dsh/skills/research-scan/references/troubleshooting.md) · [路线图](.dsh/skills/research-scan/references/roadmap.md)

欢迎通过 Issue 反馈问题，提供 Python 版本、所用来源、复现步骤和已去除凭据的错误信息。新增来源或修改筛选逻辑时，欢迎提交 Pull Request，并说明字段映射、失败处理和验证方式。

## 许可证

本项目采用 [MIT License](LICENSE)。采集到的第三方内容遵循各自来源的使用条款与许可。
