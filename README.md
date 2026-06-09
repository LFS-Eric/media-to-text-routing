# media-to-text-routing

把音频和视频转成长期可保存、可搜索、可阅读的文字资产。

这是一个 Agent Skill，可以安装到 Codex，也可以安装到 Claude Code。它负责判断不同来源的视频或录音该走哪条转文稿路线，并尽量把最终产物收敛成 Markdown 文稿；本地录音场景也可以保留带时间戳的 JSONL。

默认转写路线是百度网盘听记。百度听记不可用时，任务会停止，不会自动切换到本地 ASR。

## 支持的 Agent

可安装到：

- Codex
- Claude Code

安装后的入口文件：

```text
Codex:       ~/.codex/skills/media-to-text-routing/SKILL.md
Claude Code: ~/.claude/skills/media-to-text-routing/SKILL.md
```

## 交给 Agent 安装

可以把下面这段话交给 Codex 或 Claude Code：

```text
请从 https://github.com/LFS-Eric/media-to-text-routing 安装这个 Agent Skill。

根据当前 Agent 选择正确的本地目录：
- Codex: ~/.codex/skills/media-to-text-routing
- Claude Code: ~/.claude/skills/media-to-text-routing

安装后运行 scripts/setup.py 和 scripts/doctor.py。
不要提交或打印任何 Cookie、token、浏览器会话、本地媒体文件或私人配置。
```

## 手动安装

Codex：

```bash
git clone https://github.com/LFS-Eric/media-to-text-routing.git
mkdir -p ~/.codex/skills
cp -R media-to-text-routing ~/.codex/skills/media-to-text-routing
python3 ~/.codex/skills/media-to-text-routing/scripts/setup.py
python3 ~/.codex/skills/media-to-text-routing/scripts/doctor.py
```

Claude Code：

```bash
git clone https://github.com/LFS-Eric/media-to-text-routing.git
mkdir -p ~/.claude/skills
cp -R media-to-text-routing ~/.claude/skills/media-to-text-routing
python3 ~/.claude/skills/media-to-text-routing/scripts/setup.py
python3 ~/.claude/skills/media-to-text-routing/scripts/doctor.py
```

Windows 用户如果没有 `python3`，可以试：

```powershell
py -3.11 scripts/setup.py
py -3.11 scripts/doctor.py
```

## 运行环境

已验证环境：

```text
macOS + Python 3.10+ + ffmpeg + 百度网盘可用登录态
```

Windows 当前只按以下范围支持：

```text
Windows 11 + Python 3.10+ + Chrome + ffmpeg + 百度网盘可用登录态
```

如果缺少 ffmpeg：

```bash
# macOS
brew install ffmpeg
```

```powershell
# Windows
winget install Gyan.FFmpeg
```

`setup.py` 会把 `yt-dlp` 等 Python 依赖安装到 Skill 自己的 `.venv` 里。

## 工作区

默认工作区：

```text
~/Desktop/media to text/
├── _tmp/
└── 已校对/
    ├── 视频/
    └── 录音/
```

本机私人配置文件：

```text
~/.media-to-text-routing/config.json
```

这个文件不提交到 GitHub。公开仓库只提供 `config.example.json` 作为模板。

## 路由规则

- 只下载、不转文稿的任务，默认把媒体保存到 `~/Downloads`。
- 转文稿任务里的临时视频、音频、字幕和状态文件，放到 `<工作区>/_tmp/`。
- 最终文字资产放到 `<工作区>/已校对/`。
- 转写引擎固定为百度网盘听记。
- 百度听记不可用时，停止任务并说明卡点。
- 不使用 Whisper、faster-whisper、MLX Whisper 或其他本地 ASR 作为备用路线。

## 验证

首次使用前运行：

```bash
python3 scripts/setup.py
python3 scripts/doctor.py
```

发布或修改前运行：

```bash
python3 scripts/validate_package_safety.py
python3 -m py_compile scripts/*.py
```

## 安全边界

不要提交：

```text
.venv/
.venv-py312/
_tmp/
已校对/
browser_session/
Cookies
Login Data
.env
*.mp4
*.m4a
*.mp3
*.wav
*.cookie
*.token
```

百度网盘必须由本机用户自己登录。不要把 Cookie、密码、token 或浏览器会话数据粘贴到聊天、代码、日志或公开文件里。

## 许可证说明

`vendor/douyin-downloader/` 中保留了抖音 API 客户端所需的最小代码，并保留其原 MIT license。和本 Skill 无关的上游可选组件，例如本地转写工具、服务端代码、测试和媒体素材，已经排除。
