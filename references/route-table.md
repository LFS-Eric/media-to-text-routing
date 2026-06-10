# 路由表

## 总原则

来源明确后走固定路线，不要每次把所有路线都试一遍。

优先级：

```text
已验证可用且允许使用的字幕
-> 临时视频/音频
-> 百度网盘听记
```

如果百度网盘听记不可用，停止任务并说明卡点。不要改走本地 ASR。

## YouTube

默认：

```text
URL -> 字幕可用性检查
-> 字幕可用且允许使用：Markdown -> 校对 -> 最终 Markdown
-> 字幕不可用或复制受限：临时音频 -> 百度听记 -> Markdown -> 校对 -> 最终 Markdown
```

规则：

- 字幕复制受限不是停止条件，只是不走字幕复制路线。
- 如果平台字幕不能复制、不能访问或触发限制，改走临时音频和百度网盘听记。
- 百度听记不可用时才停止任务并说明卡点。
- 不绕过付费墙、DRM 或访问控制。

## Bilibili

默认：

```text
链接或 source cards -> manifest -> view 接口 subtitle.list
-> 检查可用 subtitle_url
-> 无可用字幕则只下载音频
-> 百度网盘听记
-> 导入 Markdown
-> 验证
-> 清理
```

规则：

- 不信 `subtitle_count`。
- 看 `subtitle_url` 或 `usable_subtitle_count`。
- 中文无字幕批量默认 `process-baidu`。
- 不使用 `process` / 本地 ASR 作为替代路线；百度不可用就停止。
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
主题 -> 宽召回 -> source_cards.jsonl -> transcript_queue.jsonl -> 校验 -> 按来源分流
```

第一阶段优先宽召回，不做过度精筛。精筛放到逐字稿出来之后。
