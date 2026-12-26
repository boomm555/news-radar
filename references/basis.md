# 方法依据与取舍

实际集成 [Horizon 固定版本](https://github.com/Thysrael/Horizon/tree/2d6241af18d6ee4a6e1064cf9f636c4035e6dea7) 的部分模块。保留 engine/horizon/LICENSE 中的 MIT 授权和版权声明。scripts/bridge.py 负责衔接。依赖校验值来自该版 uv.lock。下列其他项目仅作设计参考。工具本身不具有真实性背书作用。

## 开源项目与公开数据工程

- [RSSHub](https://github.com/DIYgod/RSSHub) 与 [FreshRSS](https://github.com/FreshRSS/FreshRSS) 分别给出来源接入、订阅与分组的思路。本技能内置原生订阅，另可将 OPML 导入自己的阅读器。只有在原站无合适订阅且允许访问时才考虑额外转换。
- [TrendRadar](https://github.com/sansan0/TrendRadar) 把热榜、筛选与 RSS 放在一起。[World Monitor](https://github.com/koala73/worldmonitor) 将信息按地理和事件背景组织。这里借鉴主题发现和地区对读，不把自动概括当证据。
- [Media Cloud](https://search.mediacloud.org/) 适合比较媒体集合和时间区间。[GDELT](https://gdeltproject.org/about.html) 用于了解不同语种的报道分布。样本边界、翻译误差、转载网络都会改变统计量。
- 参考公开的 [news-aggregator-skill](https://github.com/cclank/news-aggregator-skill/blob/main/SKILL.md) 对多源输入的组织，以及 [fact-check](https://github.com/soilSpoon/skills/blob/main/skills/fact-check/SKILL.md) 对文章、文本和链接的处理方式。这里使用逐项追溯和可复查的直接链接，保留不确定判断，不依赖外部技能或多代理。

## 核验依据

- [Reuters 的采编准则](https://reutersagency.com/about/standards-values/) 与 [AP 的新闻原则](https://www.ap.org/wp-content/uploads/2026/02/THE-ASSOCIATED-PRESS-STATEMENT-OF-NEWS-VALUES-AND-PRINCIPLES-1.pdf) 促使我们区分具名与匿名、直接知情与转述，标明引证层级。
- [AFP 核查方法](https://factcheck.afp.com/How-we-work) 给出核心断言的独立来源标准及影像回溯流程。[Full Fact](https://fullfact.org/about/frequently-asked-questions/) 强调用原表和文件核对语境与口径。
- [BBC 公正性准则](https://downloads.bbc.co.uk/guidelines/editorialguidelines/pdfs/bbc-editorial-guidelines-section-4-impartiality.pdf) 提示要按证据分量分配篇幅。[Digital Inquiry Group 的横向阅读研究](https://cor.inquirygroup.org/research/lateral-reading-on-the-open-internet/) 支持先离开陌生网站，到外部调查信息提供者的做法。
- “原件可核”“独立互证”等状态是本技能为便于中文阅读设计的表示方式，不是上述机构的联合评级。原件只能证明其直接记载的事项。

## 社区提供的工作习惯

[Hacker News](https://news.ycombinator.com/item?id=45459233) 和 [Reddit RSS 社区](https://www.reddit.com/r/rss/comments/1ja5cre) 有读者分享把高频源隔离、按文件夹筛选的经验。[V2EX](https://s.v2ex.com/t/833096) 有人建议从关键词出发主动追查。本技能把这些建议做成每源抽样、按词二次搜索和低热度补漏。它们属于个体经验，不能证明某种阅读法对所有人最优。
