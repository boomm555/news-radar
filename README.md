# News Radar · 中文新闻核验

把多篇报道整理成一件事，把每个重要判断追溯到具体证据。适合做五分钟简报、核查热搜、比较媒体和追踪更正。

> 两家媒体分别从上海和合肥发稿，都引用同一家铁路公司的假期客流预测。这里有两篇报道、一个预测源头。五天预计发送的旅客数也不能写成元旦当天的实际客流。

## 给 Meta Muse 使用

打开 [MUSE.txt](MUSE.txt)，将文本复制进 Muse 对话，或把文件作为附件发给它。然后发一句请求。

> 请按我给你的 News Radar 规则，用网页浏览核查过去 24 小时最值得知道的 5 件事。用中文写，每件附原始链接、证据状态和仍未确认的部分。读不到原文就说明，别按转载次数判断可信度。

也可把[纯文本链接](https://raw.githubusercontent.com/boomm555/news-radar/main/MUSE.txt)和请求一起发给 Muse，让它先确认能读到文件。若读取失败，请直接粘贴内容。公开文件无需提供 GitHub 密钥。

这是供 Muse 阅读的工作指引。Meta 的[技能说明](https://www.meta.com/help/superintelligence/2797651547267109/)介绍的是内置能力，[入门指南](https://www.meta.com/help/superintelligence/1331373868832401/)说明了文件的用法。这里不假定 Muse 能从 GitHub 安装第三方技能、运行 Python 或自动保留跨会话历史。

## 给支持 Agent Skills 的助手使用

仓库根目录包含 [SKILL.md](SKILL.md)。支持 GitHub 仓库导入的客户端可使用当前仓库网址。手动安装时，将解压后的目录命名为 `news-radar`，放入客户端的技能目录，确保直接包含 `SKILL.md`。不同客户端的可用工具、权限和导入方式各异。

| 环境 | 可用能力 |
| --- | --- |
| 能阅读文字和搜索网页 | 按规则找原件、查反例、比较报道和标记不确定性 |
| Python 3.10 以上，无第三方依赖 | `python scripts/radar.py --list` 可查看 34 个公开 RSS 入口，另支持采集和导出 OPML |
| Python 3.12 和随附依赖 | Horizon 采集、链接合并、按会话提供的事件分组筛选、按需留档和本地历史检索 |

增强模式建议使用独立的 Python 3.12 虚拟环境。激活后从仓库根目录运行下列命令。

```sh
python -m pip install --require-hashes -r scripts/requirements.txt
python -B scripts/bridge.py doctor
```

[操作说明](references/horizon.md)涵盖采集、候选分组和复查。每天 2–3 条的个人简报见[个人早报模式](references/briefing.md)。[信源清单](references/sources.md)、[核查细则](references/verify.md)、[成稿检查](references/report.md)和[方法依据](references/basis.md)也可单独阅读。

## 数据与边界

- RSS、Hacker News、Google News 和 GDELT 只提供线索，可能出现限流、空窗或截断。专题查询会把关键词发送给相应服务，请只使用公开信息。
- 语义分组、优先级、原件复核和来源独立性判断由当前助手完成。脚本能检查已标注的来源和重复网址，无法自动证明事实。无需另配模型密钥。
- 公开版没有个人简报或检索记录。只有显式执行入库才会另存 Markdown 和 JSON。默认档案位于运行环境的 `~/.news-radar/library`，可用 `--library` 指定其他目录。聊天记录按各平台自身设置管理。
- 本项目以 [MIT 许可](LICENSE) 发布。复用 [Thysrael/Horizon](https://github.com/Thysrael/Horizon/tree/2d6241af18d6ee4a6e1064cf9f636c4035e6dea7) 的部分原始模块。对应版权与 MIT 许可见 [engine/horizon/LICENSE](engine/horizon/LICENSE)。请通过本仓库的脚本调用，子目录不包含上游完整应用。
