# media-to-text-routing

媒体获取与文字资产的统一 Agent Skill。它负责下载确定的公开视频、提取字幕、生成一次性 TXT/SRT，以及把在线或本地音视频整理成长期可搜索的 Markdown/时间戳 JSONL。

互联网发现由 `agent-reach` 负责：它搜索候选、读取平台元数据和评论；确定 URL 后交给本 Skill 获取和加工。

## 输出层级

- 只下载：默认保存到 `~/Downloads`，不会自动升级成转稿。
- 临时 TXT/SRT：平台字幕优先；无字幕时调用本机 `~/.venvs/asr` 和已有模型，禁止下载新模型。
- 长期资产：字幕或百度网盘听记优先；百度不可用时使用本机既有 ASR，再执行校对、结构化和验收。
- 用户只说“转成文字”时默认长期成稿；明确说临时、原始字幕、TXT/SRT 时走短路线。

DOCX、飞书和截图不在这里重复封装；需要时调用对应专项能力。

本地 fallback 只生成带 `draft_requires_proofreading` 的 `.draft.md/.draft.jsonl`，而且 JSONL 必须有真实时间戳。Agent 按 `proofreading-rules` 完成校对和验收后，才能将其移动到正式目录。

所有长期路线共用同一状态机：`draft_requires_proofreading → Agent 校对验收 → promote gate → proofread_verified`。平台字幕和百度原稿也不能直接冒充 final；正式目录只接受带 `proofread_verified` 状态的资产。

## 安装

```bash
git clone https://github.com/LFS-Eric/media-to-text-routing.git
cd media-to-text-routing
stage="$(mktemp -d)"
rsync -a --delete \
  --exclude='.git/' --exclude='.venv/' --exclude='__pycache__/' --exclude='*.pyc' \
  --exclude='.cache/' --exclude='runtime/' --exclude='evolution.json' \
  ./ "$stage/"
python3 "$stage/scripts/validate_package_safety.py"
mkdir -p ~/.codex/skills/media-to-text-routing
rsync -a --delete \
  --exclude='.venv/' --exclude='__pycache__/' --exclude='*.pyc' \
  --exclude='.cache/' --exclude='runtime/' --exclude='evolution.json' \
  "$stage/" ~/.codex/skills/media-to-text-routing/
rm -rf "$stage"
python3 ~/.codex/skills/media-to-text-routing/scripts/setup.py
python3 ~/.codex/skills/media-to-text-routing/scripts/doctor.py --route long
```

Claude Code 兼容安装路径是 `~/.claude/skills/media-to-text-routing`。源码仓库是编辑权威，安装目录只是验证后同步的副本。同步协议先在临时 staging 校验，再用 `rsync --delete` 删除受管范围内的陈旧文件；排除项会保留 live overlay，不会把 Git 历史、虚拟环境、缓存或运行态复制进安装目录。

`evolution.json` 是 live-local 的经验 overlay，不属于源码受管文件，也不参与源码与安装副本的一致性比较。经过验证、值得长期保留的经验已经缝合进源码 `SKILL.md` 的 `skill-evolution` 区块；同步时必须继续排除 `evolution.json`。

`setup.py` 只安装 Skill 自己的下载和抖音依赖。它不会修改 `~/.venvs/asr`，也不会下载 ASR 模型。

## 常用入口

```bash
# 默认单条完整视频，保存到 ~/Downloads
python3 scripts/download_media.py "URL"

# 显式下载播放列表、自定义目录/文件名、读取浏览器 Cookie 到内存
python3 scripts/download_media.py "URL" --playlist
python3 scripts/download_media.py "URL" --output-dir /path/to/folder --filename "名称"
python3 scripts/download_media.py "URL" --cookies-from-browser chrome

# 下载后生成一次性 TXT（无字幕场景使用本地 ASR）
python3 scripts/download_media.py "URL" --basic-transcript

# 已有本地文件，一次性 TXT/SRT；严格使用现有离线模型
~/.venvs/asr/bin/python scripts/local_asr.py /path/to/media.mp4 --formats txt,srt

# 长期工作流
python3 scripts/youtube_subtitle_pipeline.py --help
python3 scripts/youtube_long_form.py "YOUTUBE_URL" --task-id one-video
python3 scripts/baidu_listennote_pipeline.py --help
python3 scripts/bilibili_pipeline.py --help
python3 scripts/douyin_batch_to_markdown.py --help
```

YouTube 单条长期任务的无字幕链由 `youtube_long_form.py` 执行：字幕失败后下载低码率音频，随后百度听记；百度失败才进入本地 ASR 草稿。队列任务可以跳过失败候选继续，但单条入口必须完整执行这条链。

通用下载使用 yt-dlp，默认 `--no-playlist`、MP4 合并和兼容格式选择。单条抖音链接自动走现有签名 fallback；Cookie 只在内存读取，不导出明文文件。Bilibili 的搜索、详情和字幕发现优先复用 Agent Reach 的 `bili-cli/OpenCLI`，本 Skill 负责媒体获取和正式交付。

## 工作区

```text
~/Desktop/media to text/
├── _tmp/
└── 已校对/
    ├── 视频/
    └── 录音/
```

私人配置位于 `~/.media-to-text-routing/config.json`。转稿过程文件进入 `_tmp/<task-id>/`；最终长期文稿进入 `已校对/`；明确下载的媒体进入 `~/Downloads` 或用户指定目录。

## 验证

```bash
python3 scripts/validate_package_safety.py
python3 -m py_compile scripts/*.py tests/*.py
python3 tests/run_all.py
```

验证源码与安装副本一致时，只比较受管文件；必须排除 `.git/`、`.venv/`、缓存、运行态和 `evolution.json`。目录时间戳不作为一致性证据，使用相对路径与 SHA-256 比较。

## 安全边界

不要提交或打印浏览器 Cookie、百度凭据、密码、token、`.env`、浏览器会话、本地媒体和私人配置。不绕过付费墙、DRM 或访问控制。

`vendor/douyin-downloader/` 只保留抖音 API 签名客户端所需的最小 MIT 代码，不重复维护第二份 vendor 或独立运行环境。
