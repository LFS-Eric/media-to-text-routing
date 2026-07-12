# 路由表

## 总原则

来源明确后走固定路线，不要每次把所有路线都试一遍。

优先级：

```text
已验证可用且允许使用的字幕
-> 临时视频/音频
-> 百度网盘听记
```

如果百度网盘听记不可用，运行共享 `local_fallback.py`，只使用既有离线模型，再继续校对和验收。

## YouTube

默认：

```text
URL 或 transcript_queue.jsonl
-> scripts/youtube_subtitle_pipeline.py
-> yt-dlp + Chrome cookies + skip download + ignore no formats
-> 字幕文件 json3
-> Markdown -> 校对 -> 最终 Markdown
-> 确认没有字幕文件：临时音频 -> 百度听记 -> Markdown -> 校对 -> 最终 Markdown
```

规则：

- 正常入口是 `scripts/youtube_subtitle_pipeline.py`。
- 底层命令必须保留这组关键参数：`--cookies-from-browser chrome --skip-download --ignore-no-formats-error --write-subs --write-auto-subs`。
- 字幕复制受限、bot check、`Only images are available`、视频格式不可用，都不是字幕路线失败；这些情况先用 Chrome cookies 和 `--ignore-no-formats-error` 修正。
- 不切到 AppleScript、Chrome UI、Invidious、`youtube-transcript-api` 作为常规兜底。它们只能做诊断，不做主交付路线。
- 只有 `yt-dlp` 字幕路线确认没有字幕文件输出，才改走临时音频和百度网盘听记。
- 百度听记不可用时使用本机既有 ASR fallback；禁止安装依赖或下载模型。本地结果仍需校对验收。
- 不绕过付费墙、DRM 或访问控制。

## Bilibili

默认：

```text
Agent Reach source cards 或显式 manifest -> 检查其中已有的 subtitle_url
-> 检查可用 subtitle_url
-> 无可用字幕则只下载低码率安全音频
-> 百度网盘听记
-> 导入 Markdown
-> 验证
-> 清理
```

规则：

- 不信 `subtitle_count`。
- 看 `subtitle_url` 或 `usable_subtitle_count`。
- 中文无字幕批量默认 `process-baidu`，百度失败自动进入既有本地 ASR fallback。
- 转文稿只需要语音可识别，默认选择低码率音频；不要用 `bestaudio` 下载高码率音频。
- 上传百度的临时音频名必须用 ASCII 安全名，例如 `bilibili_001_BVxxxx.m4a`；最终 Markdown 仍保留原标题。
- 上传模式默认且标准只走 `pcs`；未检测到 `BaiduPCS-Go` 或 PCS 未登录时不自动退回 web，直接进入既有本地 ASR fallback。
- 百度批处理中某条失败时，先导入已经成功的听记结果，再只重跑失败项。
- 百度优先；不可用时才用 `scripts/local_asr.py` 的既有离线模型，并继续校对验收。
- 多分 P 视频要谨慎；用户要完整单条文稿时，优先筛单 P。

## Douyin

单条默认：

```text
抖音专用下载 -> 临时媒体 -> 音频 -> 百度听记 -> Markdown
```

作者批量默认：

```text
短链/作者页 -> sec_uid -> manifest -> 每 5 条一批 -> audit -> Markdown -> 清理
```

不要把抖音作者页直接丢给普通 `yt-dlp` 当第一路线。

## 小鹅通

默认：

```text
课程页或本地课程媒体 -> 音频采集/提取 -> 百度听记 -> 精校 Markdown
```

不把小鹅通视频长期作为本地最终资产。

## 本地录音或本地中文视频

默认：

```text
本地媒体 -> 轻量语音音频 -> 百度听记 -> Markdown + JSONL
```

正式处理前先 `doctor` 或 dry-run。JSONL 必须保留时间戳。

## 主题找源

默认：

```text
Agent Reach 宽召回与平台筛选 -> 交付 source_cards.jsonl / transcript_queue.jsonl
-> Media to Text 校验队列 -> 获取媒体/字幕 -> 生成 draft -> 校对 -> promote gate -> final
```

主题发现的唯一 Owner 是 Agent Reach；Media to Text 不搜索候选，只消费并校验交接物。任何字幕、百度原稿或本地 ASR 结果都先是 draft，不得直接进入正式目录。
