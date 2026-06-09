---
name: media-to-text-routing
description: 当用户要把音频或视频变成长期可保存、可搜索、可阅读的文字资产时使用，包括 YouTube/Bilibili/Douyin/小鹅通/本地录音、逐字稿、校对 Markdown、带时间戳 JSONL、百度网盘听记、source_cards/transcript_queue，或询问某个来源该走哪条转文稿路线。用户只说“转文稿”“逐字稿”“校对 Markdown”“视频找源并转文字”“百度听记”“为什么不用本地 ASR”时也要触发。
---

# 音视频转文稿路由

## 目的

把不同来源的音频、视频，稳定转成长期可用的文字资产。

这里的目标不是“下载视频”，也不是“跑一次语音识别”，而是判断最稳路线：

```text
输入是什么
-> 有没有可用字幕
-> 是否需要临时音频/视频
-> 是否能走百度听记
-> 最终交付 Markdown 还是 Markdown + JSONL
-> 哪些中间证据保留，哪些清理
```

## 先判断什么

执行前先分清 5 件事：

1. 用户要的是长期文字资产、临时下载，还是只找候选来源？
2. 来源是什么：YouTube、Bilibili、Douyin、小鹅通、本地文件、未知网页，还是一个主题？
3. 最终要什么：只要 Markdown、Markdown + JSONL，还是 source queue？
4. 百度网盘听记是否可用？
5. 最终文件放哪里？

如果用户只是说“下载这个视频”“临时保存一下”，默认只下载到 `~/Downloads`，不要擅自升级成转文稿项目。

如果用户要“帮我找某主题的视频再转文稿”，先读 `references/video-source-research.md`，并在开始前确认找源范围、平台配额、时间范围、硬筛选标准和是否允许调用 subagents。用户没有明确同意调用 subagents 时，不要直接调用；先说明调用与不调用的区别。

## 默认配置

默认配置：

```text
长期工作区：~/Desktop/media to text
临时目录：~/Desktop/media to text/_tmp
最终视频文稿：~/Desktop/media to text/已校对/视频
最终录音文稿：~/Desktop/media to text/已校对/录音
用户明确下载的视频/音频：~/Downloads
```

配置文件：

```text
~/.media-to-text-routing/config.json
```

默认转写引擎只有一个：

```text
baidu_netdisk_listennote
```

如果百度听记不可用、未授权、后端缺失、上传失败且无法恢复，直接停止任务并说明卡点。不要自动切到本地 ASR，不要用 Whisper、faster-whisper、MLX Whisper 顶上。

## 默认保存位置

分两种，不要混：

```text
用户明确要下载视频/音频文件：
~/Downloads

转文稿任务里的临时视频、临时音频、原始字幕、状态文件：
~/Desktop/media to text/_tmp/<task-id>/
```

也就是说：**用户要拿到手的下载文件，默认放下载文件夹；转文稿过程中的中间媒体，不默认放下载文件夹。**

最终文字资产仍按项目规则放：

```text
已校对/视频/...
已校对/录音/...
```

如果用户明确指定输出到 `~/Downloads`，按用户指定来。

## 路由表

| 来源 | 默认路线 | 关键取舍 |
|---|---|---|
| YouTube | 平台字幕 -> Markdown -> 校对 -> 清理 | 能抓字幕就不下载；没有可用字幕再临时下载媒体。 |
| Bilibili | manifest -> 检查可用 `subtitle_url` -> 临时音频 -> 百度听记 -> Markdown | 不信 `subtitle_count`；中文无字幕默认百度听记；百度不可用就停止。 |
| Bilibili 主题包 | source cards / queue -> manifest -> 百度听记 -> import -> verify -> cleanup | 最终平铺到 `已校对/视频/<主题名>/Bilibili/`，不按 UP 主拆层。 |
| Douyin 单条 | 抖音专用下载 -> 临时媒体 -> 百度听记 -> Markdown | 不默认走普通 `yt-dlp`；百度不可用就停止。 |
| Douyin 作者批量 | 作者页/短链 -> `sec_uid` -> manifest -> 分批 audit -> Markdown | 支持按 `aweme_id` 断点续跑；成功后清理临时媒体。 |
| 小鹅通 | 课程页/本地课程媒体 -> 专用采集或音频提取 -> 百度听记 -> 精校 Markdown | 不长期保留课程视频。 |
| 本地录音/本地视频 | 轻量音频 -> 百度听记 -> 校对 Markdown + JSONL | 只走百度听记；JSONL 必须保留时间戳和正文。 |
| 主题找源 | 宽召回 -> `source_cards.jsonl` -> `transcript_queue.jsonl` -> 再按来源分流 | 找源阶段不下载、不转写。 |
| 未知来源 | 先检查来源、访问权限、字幕和最终资产类型 | 不要直接下载或转写。 |

路线不确定时再读：`references/route-table.md`。

主题找源必须读：`references/video-source-research.md` 和 `references/source-card-contract.md`。

转写结果进入最终 Markdown 前必须按 `references/proofreading-rules.md` 做清洗与校对；校对只修可读性、术语、断句和明显识别错误，不改写、不总结、不新增观点。

## 交付规则

状态用目录表达，不写进文件名。

平台视频，单来源或作者归档：

```text
已校对/视频/<平台>/<博主或来源名>/<视频标题>.md
```

主题批量：

```text
已校对/视频/<中文主题名>/<视频标题>.md
已校对/视频/<中文主题名>/Bilibili/<视频标题>.md
```

本地录音：

```text
~/Desktop/media to text/已校对/录音/<录音名>.md
~/Desktop/media to text/已校对/录音/<录音名>.jsonl
```

文件名不要写 `最终版`、`已校对`、`校对清洗版`。

文稿头部模板见：

```text
templates/platform_header.md
templates/recording_header.md
```

## 安全边界

不要导出、打印、打包、提交这些东西：

```text
浏览器 Cookie
BDUSS
STOKEN
密码
token 值
.env
browser_session/
Cookies
Login Data
```

默认已把百度网盘听记视为授权路线：可以在支持的平台读取本机百度网盘登录态到内存，并上传派生音频做听记。macOS 支持读取 `BaiduNetdisk.app` 登录态；Windows 暂不承诺读取百度网盘桌面客户端 Cookie，优先使用 BaiduPCS-Go 或 Chrome 网页登录态。不要让用户把 Cookie、密码、token 粘贴进聊天、代码或文档。

默认配置不允许本地 ASR fallback。百度听记不可用时停止，不要换成本地转写。

不绕过付费墙、DRM 或访问控制。小鹅通路线默认建立在用户已有课程权限上。

## 执行入口

优先使用 Skill 内置入口，不依赖旧项目目录。下面的 `<skill-root>` 指当前 Agent 安装这个 Skill 的目录，例如 Codex 的 `~/.codex/skills/media-to-text-routing` 或 Claude Code 的 `~/.claude/skills/media-to-text-routing`：

```text
<skill-root>/scripts/baidu_listennote_pipeline.py
<skill-root>/scripts/bilibili_pipeline.py
<skill-root>/scripts/douyin_batch_to_markdown.py
<skill-root>/scripts/validate_source_cards.py
```

执行前先跑：

```bash
python3 <skill-root>/scripts/doctor.py
```

打包或复制 Skill 前先跑：

```bash
python3 <skill-root>/scripts/validate_package_safety.py
```

实现细节见：`references/implementation-pointers.md`。

## 验收

任务完成时至少检查：

- 最终文件存在于 `已校对/` 或用户指定目录。
- 平台视频 Markdown 保留原链接或足够来源信息。
- 本地录音 JSONL 每行有时间戳和正文。
- `_tmp/` 没有需要长期保留但还没转移的唯一内容。
- 最终稿标记为 `baidu_netdisk_listennote`。
- 找源任务的 `source_cards.jsonl` 和 `transcript_queue.jsonl` 都通过校验。

## 不适用场景

- 用户只是要下载/保存视频文件。
- 已经有文稿，用户要教材化、截图、DOCX 或同步飞书；这不是本 Skill 范围，交给相应的文稿整理或文档导出流程。
- 用户只想找候选链接，不转写；先走视频来源研究。
- 和音视频转文字资产无关的任务。
