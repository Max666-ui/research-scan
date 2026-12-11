# 一手网页资料

当前支持一次性采集八个公开来源，无必填凭据。确认用户所需材料和窗口后使用[网页计划模板](../../assets/plan-web.yaml)。

| 通道 | 已接入来源 |
| --- | --- |
| RSS | `openai_news`、`deepmind_blog`、`google_research_blog`、`msr_blog`、`qwen_blog`、`meituan_tech` |
| sitemap | `anthropic_sitemap`、`bytedance_seed` |

用 `sources --capability web_tracking --implemented` 查当前可执行的来源。状态化追踪未接入，`tracking.enabled` 须为 false。

## 采集与筛选

- 日期窗口默认最近 90 天，以 `scope.timezone` 为准，默认 Asia/Shanghai。需要明确窗口时同时填写 from/to。每来源默认最多 20 条，上限可设为 1–200。
- 每个来源一个 job。terms 只用于本地命中计数和排序。语言仅在来源提供语言且用户设了筛选时过滤，日期或语言未知的条目保留并标注。材料类型取注册表中的首个材料类型。
- RSS/Atom 读取条目标题、链接、发布日期、摘要、正文摘录和可用的作者/类别。摘要和摘录清洗后各最多 4000 字符，候选按规范 URL 归并并保留出处。
- sitemap 只处理配置栏目中的同源文章，最多展开三个同源子 sitemap。按 `lastmod` 优先处理窗口内的 URL，报告注明这是页面更新时间。重定向响应计入来源或文章缺口。
- sitemap 抓取前检查 robots.txt。被禁止的页面跳过。无法读取规则时标记「robots 未验证」。文章响应限 2 MB，正文只留最多 4000 字符的摘录；文章失败和截断见 manifest。
- 证据字段为 `title`、`abstract`、`content_excerpt`。逐字证据引用条目或文章 URL，不引用 feed 根地址。报告只引用支持判断的短片段，禁止转载全文。
- 已有分页自动冻结，部分覆盖仍可进入 screen。在报告列出失败来源、文章跳过、上限及未知日期。冻结后补采用新 run。
