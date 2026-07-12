---
name: media-to-text-routing
description: 媒体获取与文字资产的唯一 Owner。当用户要下载或保存公开视频、提取字幕、把本地或在线音视频转成临时 TXT/SRT，或整理为长期可搜索的 Markdown/时间戳 JSONL 时使用。用户只说“转成文字”时默认长期成稿；明确说临时、原始字幕、TXT/SRT 时才走基础短路线。主题搜索、候选视频、平台元数据、评论和调研阶段临时读字幕由 agent-reach 负责，确定 URL 后交给本 Skill。
---

# 音视频转文稿路由

## 用途与输出限定

本 Skill 的所有输出仅供用户**个人学习与本地知识库使用**：

- 转写结果落到用户本机的 `~/Desktop/media to text/已校对/` 或指定 vault。
- 不发布、不再分发、不对外共享。
- 平台公开字幕在这种用途下视为可直接整理为个人学习 Markdown 的素材；只有在用户明确说要发布、商用、或来源本身有访问限制（付费墙/DRM/未授权课程）时，才需要切换路线或拒绝。

执行任何转写、字幕抽取、找源动作时按上述前提走，不要默认按"对外发布"标准做版权回避。

## 目的

把不同来源的音频、视频，稳定转成长期可用的文字资产。

本 Skill 同时负责媒体文件获取和文字加工，但按完成标准选择最短路线：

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

1. 用户要的是只下载、临时 TXT/SRT，还是长期文字资产？只找候选来源交给 `agent-reach`。
2. 来源是什么：YouTube、Bilibili、Douyin、小鹅通、本地文件、未知网页，还是一个主题？
3. 最终要什么：只要 Markdown、Markdown + JSONL，还是 source queue？
4. 长期成稿时百度网盘听记是否可用；不可用时本机既有 ASR 是否可作为 fallback？
5. 最终文件放哪里？

如果用户只是说“下载这个视频”“临时保存一下”，默认只下载到 `~/Downloads`，不要擅自升级成转文稿项目。

如果用户要“找某主题的视频并整理成文稿”，先由 `agent-reach` 完成发现、筛选和 `source_cards.jsonl`；它把确定 URL 或 `transcript_queue.jsonl` 交给本 Skill。本 Skill 从获取媒体或字幕开始，直接跑到约定产物。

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

完整路径规则见：`references/path-policy.md`。无论当前线程有没有项目目录，都不要默认把转文稿过程文件写进 Codex 线程的 `work/`、`outputs/` 或当前 cwd；除非用户明确说这是临时测试。

长期成稿默认引擎：

```text
baidu_netdisk_listennote
```

百度听记不可用、未授权或上传失败且无法恢复时，使用 `scripts/local_asr.py` 调用 `~/.venvs/asr` 和已有缓存模型；该脚本强制离线，不安装依赖、不下载模型。本地结果仍必须进入校对与验收。临时 TXT/SRT 则优先平台字幕，无字幕直接使用该本地短路线。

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
| 只下载确定 URL | `download_media.py` -> `~/Downloads` 或指定目录 | 默认单视频；只有显式 `--playlist` 才下载播放列表；不升级为转稿。 |
| 临时 TXT/SRT | 平台字幕优先；没有字幕 -> `local_asr.py` | 只做一次性基础输出，不进入长期库；默认 TXT，明确要字幕才加 SRT。 |
| YouTube | 单条或少量确定链接：`youtube_subtitle_pipeline.py` -> Markdown；主题队列：`youtube_queue_runner.py` 按队列逐条跑，达到目标数量立即停止；彻底无字幕 -> 临时音频 -> 百度听记 -> Markdown | 个人学习用途下，字幕可直接用；主题批量不要一次性盲跑全部 URL；bot check / no formats 先按字幕路线修正参数，不直接跳百度。 |
| Bilibili | Agent Reach 用 bili/OpenCLI 做发现；本 Skill 检查可用 `subtitle_url` -> 低码率安全音频 -> 百度听记或本地 fallback -> Markdown | 不信 `subtitle_count`；不在本 Skill 重复维护主题发现。 |
| Bilibili 主题包 | source cards / queue -> manifest -> 低码率安全音频 -> 百度听记 -> import -> verify -> cleanup | 最终平铺到 `已校对/视频/<主题名>/Bilibili/`，不按 UP 主拆层；上传百度的临时音频名必须 ASCII 安全。 |
| Douyin 单条 | 抖音专用下载 -> 临时媒体 -> 百度听记或本地 fallback -> Markdown | 不默认走普通 `yt-dlp`。 |
| Douyin 作者批量 | 作者页/短链 -> `sec_uid` -> manifest -> 分批 audit -> Markdown | 支持按 `aweme_id` 断点续跑；成功后清理临时媒体。 |
| 小鹅通 | 课程页/本地课程媒体 -> 专用采集或音频提取 -> 百度听记 -> 精校 Markdown | 不长期保留课程视频。 |
| 本地录音/本地视频 | 轻量音频 -> 百度听记，失败走本地 ASR -> 校对 Markdown + JSONL | JSONL 必须保留时间戳和正文。 |
| 主题找源 + 转文稿 | Agent Reach -> `source_cards.jsonl` / 确定 URL -> 本 Skill 按来源处理 | 发现与平台判断归 Agent Reach；保存与正式产物归本 Skill。 |
| 未知来源 | 先检查来源、访问权限、字幕和最终资产类型 | 不要直接下载或转写。 |

路线不确定时再读：`references/route-table.md`。

消费主题来源队列时读：`references/video-source-research.md` 和 `references/source-card-contract.md`。

转写结果进入最终 Markdown 前必须按 `references/proofreading-rules.md` 做清洗与校对；校对只修可读性、术语、断句和明显识别错误，不改写、不总结、不新增观点。

长期产物统一状态机：所有平台字幕、百度结果和本地 ASR 先写入任务 `_tmp` 并标记 `draft_requires_proofreading`；Agent 完成校对验收后，必须通过 `asset_state.promote` 写入 `proofread_verified`，才能进入正式目录。不得把 raw/draft 直接标成 final。

公开视频字幕在"用途与输出限定"前提下可直接用作个人学习素材。只有当字幕完全不存在（auto-caption 也没有）、或来源本身有访问限制（付费墙/DRM/未授权）时才停止或改路线。不要因为"这是公开平台"就默认回避字幕。

YouTube 单条字幕路线默认走 `scripts/youtube_subtitle_pipeline.py`。YouTube 主题队列必须优先走 `scripts/youtube_queue_runner.py`：从 `transcript_queue.jsonl` 逐条调用字幕管线，设置 `--target-count` 和 `--timeout-sec`，达到目标 Markdown 数量立刻停止。不要为了 5 条成品一次性盲跑 10 条以上 URL。

遇到 "Sign in to confirm you're not a bot"、"Only images are available"、视频格式不可用、网页字幕复制受限时，不要切到 AppleScript、Chrome UI、Invidious 或 `youtube-transcript-api` 反复试；先使用 `yt-dlp --cookies-from-browser chrome --skip-download --ignore-no-formats-error --write-subs --write-auto-subs`。只有该路线确认没有字幕文件输出，才进入临时音频 -> 百度听记。

路径不确定时必须读：`references/path-policy.md`。最终成品进 `已校对/`，所有 source cards、queue、manifest、字幕缓存、音频、状态和 audit 默认进 `~/Desktop/media to text/_tmp/<task-id>/`，不要散落在当前线程目录。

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

默认已把百度网盘听记视为授权路线：可以在支持的平台读取本机百度网盘登录态到内存，并上传派生音频做听记。批量交付默认要求 `BaiduPCS-Go` 可执行且已登录；macOS 可用 `BaiduNetdisk.app` 登录态辅助种入 PCS。Chrome / web 上传只作为显式手动诊断通道，不进入默认批量 SOP。不要让用户把 Cookie、密码、token 粘贴进聊天、代码或文档。

本地 ASR 只使用 `~/.venvs/asr` 与已缓存模型。禁止为 fallback 安装依赖或下载模型；找不到既有引擎时明确停止。

不绕过付费墙、DRM 或访问控制。小鹅通路线默认建立在用户已有课程权限上。

## 执行入口

优先使用 Skill 内置入口，不依赖旧项目目录。下面的 `<skill-root>` 指当前 Agent 安装这个 Skill 的目录，例如 Codex 的 `~/.codex/skills/media-to-text-routing` 或 Claude Code 的 `~/.claude/skills/media-to-text-routing`：

```text
<skill-root>/scripts/baidu_listennote_pipeline.py
<skill-root>/scripts/download_media.py
<skill-root>/scripts/local_asr.py
<skill-root>/scripts/douyin_download.py
<skill-root>/scripts/youtube_subtitle_pipeline.py
<skill-root>/scripts/youtube_long_form.py
<skill-root>/scripts/youtube_queue_runner.py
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
- 当前线程 `work/`、`outputs/` 或 cwd 没有遗留应归入长期 `_tmp/<task-id>/` 的过程文件。
- 最终稿标记为实际路线：YouTube 字幕为 `yt-dlp_youtube_subtitles`；百度听记为 `baidu_netdisk_listennote`。
- 找源任务的 `source_cards.jsonl` 和 `transcript_queue.jsonl` 都通过校验。

## 不适用场景

- 已经有文稿，用户只要 DOCX 或同步飞书：调用对应文档 Skill，不在这里重复封装。
- 用户只想搜索候选、读评论或比较频道，不产生本地文件：交给 `agent-reach`。
- 和音视频转文字资产无关的任务。


## User-Learned Best Practices & Constraints

<!-- skill-evolution:start -->

### Preferences

- 校对稿优先修正错听、断句、术语和段落结构；不要把校对等同于翻译。
- 复盘转文稿流程时，优先沉淀可删掉的游移步骤，避免下次重复做低收益探测。

### Fixes

- 成稿语言默认保持原音频/原字幕语言：用户说逐字稿、校对 Markdown、稿、文稿时，不要因为用户用中文提需求、视频标题含翻译版、或页面有中文字幕，就擅自改写成中文翻译稿。只有用户明确说翻译、中文稿、双语稿或中英对照，才改变语言。
- 小鹅通单条课程页默认没有可用字幕；识别为小鹅通后，不再把 get_subtitle_url 或字幕探测作为默认路线，只在用户明确要求查字幕时才做诊断。
- 百度听记生成最终 Markdown 前，必须对原始 JSONL 或初稿做一轮高频英文/缩写 token 审计，优先修正 ASR 常见错听，如 gbt->GPT、codecs/codec->Codex、ei/AA->AI、su->SEO、acu->AEO、mony/gi mony->Gemini、mate journey->Midjourney。

### Custom Prompts

- 校对百度听记稿时，先扫英文和缩写 token：输出高频词、可疑词和修正规则，再生成最终 Markdown。

### Constraints

- 对话语言和交付物语言必须分开判断：默认中文回复用户，但最终 Markdown 的正文语言由原始音频/字幕决定。
- 小鹅通转文稿的默认最短路径是：确认当前登录态可访问课程页 -> 调用课程/回放接口拿 lookback 媒体线路 -> 抽取轻量语音音频 -> 百度网盘听记 -> 按 proofreading-rules 校对成最终 Markdown。
- 高频 token 审计要在最终落稿前完成：统计英文 token 频次，列出可疑低频/异常 token，结合上下文定点替换；不确定的术语不要硬改，可保留并标注 [疑似：...]。

<!-- skill-evolution:end -->
