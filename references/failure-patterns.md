# 常见失败模式

- 把“YouTube 字幕复制受限 / bot check / Only images are available”理解成字幕路线失败。正确做法：先走 `youtube_subtitle_pipeline.py`，核心参数是 `--cookies-from-browser chrome --skip-download --ignore-no-formats-error --write-subs --write-auto-subs`。
- YouTube 字幕路线受阻时改走 AppleScript、Chrome UI、Invidious 或 `youtube-transcript-api`。正确做法：这些最多做诊断；主交付路线仍是 `yt-dlp` 字幕，确认没有字幕文件后才转临时音频 -> 百度听记。
- 把“字幕优先”理解成网页手动复制字幕。正确做法：YouTube 用 `yt-dlp` 直接抽字幕文件；Bilibili 用 manifest 检查可用字幕；不行再转百度听记。
- Bilibili 看 `subtitle_count`，不看 `subtitle_url`。正确做法：以 manifest 里的可用字幕 URL 为准。
- Bilibili 无字幕时在 Agent Reach 和 Media to Text 各维护一套发现逻辑。正确做法：发现交给 Agent Reach；本 Skill 只获取媒体并优先百度听记，百度不可用时才用既有本地 ASR fallback。
- Bilibili 转文稿下载高码率 `bestaudio`。正确做法：只取低码率可识别语音音频，避免把下载阶段变成瓶颈。
- Bilibili 标题里的 emoji、中文标点或超长标题直接进入百度上传文件名。正确做法：上传前统一改成 ASCII 安全临时名，最终 Markdown 再保留原标题。
- 百度批量里一条失败就放弃已成功条目。正确做法：先导入已成功听记结果，再只重跑失败项。
- 主题包按频道或 UP 主拆目录。正确做法：主题目录是最终阅读入口。
- 找源阶段过度精筛。正确做法：先宽召回，逐字稿出来后再精筛。
- 把 `_tmp` 当垃圾直接删。正确做法：先判断是否还有断点续跑、审计或候选替换价值。
- 只看 Markdown 数量验收。正确做法：同时核链接、转写方式、manifest 映射和最终路径。
- 用户只要临时下载，却升级成长期转文稿项目。正确做法：按用户最新需求收缩交付边界。
- 百度听记 `HTTP 500/408` 就判失败。正确做法：先按平台抖动处理。
- 把百度后端 `transcripts/` 输出当最终交付。正确做法：整理到 `已校对/` 或用户指定目录。
- 把 Cookie、token、登录态写进文档、日志、source card 或 Skill 包。
