# media-to-text-routing

把视频或录音转成长期可保存、可搜索、可阅读的文字资产。

## 这是什么

这是一个 Agent Skill，可以安装到 Codex，也可以安装到 Claude Code。

Codex 加载的是：

```text
~/.codex/skills/media-to-text-routing/SKILL.md
```

Claude Code 加载的是：

```text
~/.claude/skills/media-to-text-routing/SKILL.md
```

GitHub 仓库只是分发源码。安装到本机后，Skill 通过本机配置文件知道工作区和输出目录。

## 安装

Codex：

```bash
mkdir -p ~/.codex/skills
cp -R media-to-text-routing ~/.codex/skills/media-to-text-routing
python3 ~/.codex/skills/media-to-text-routing/scripts/setup.py
python3 ~/.codex/skills/media-to-text-routing/scripts/doctor.py
```

Claude Code：

```bash
mkdir -p ~/.claude/skills
cp -R media-to-text-routing ~/.claude/skills/media-to-text-routing
python3 ~/.claude/skills/media-to-text-routing/scripts/setup.py
python3 ~/.claude/skills/media-to-text-routing/scripts/doctor.py
```

## 第一次使用

```bash
python3 scripts/setup.py
python3 scripts/doctor.py
```

Windows 如果 `python3` 不存在，先试：

```powershell
py -3.11 scripts/setup.py
py -3.11 scripts/doctor.py
```

默认会创建：

```text
~/Desktop/media to text/
├── _tmp/
└── 已校对/
    ├── 视频/
    └── 录音/
```

本机配置写到：

```text
~/.media-to-text-routing/config.json
```

这个文件不进 GitHub。每个人电脑路径不一样，所以公开仓库只提供 `config.example.json`。

## 运行环境

已验证环境：

```text
macOS + Python 3.10+ + ffmpeg + 百度网盘可用登录态
```

Windows 第一版支持范围：

```text
Windows 11 + Python 3.10+ + Chrome + ffmpeg + 百度网盘可用登录态
```

Windows 缺 Python 时，先安装 Python 3.11+。

Windows 缺 ffmpeg 时，先运行：

```powershell
winget install Gyan.FFmpeg
```

macOS 缺 ffmpeg 时，先运行：

```bash
brew install ffmpeg
```

`yt-dlp` 和抖音下载依赖由 `setup.py` 安装到 Skill 自己的 `.venv` 里。

百度网盘必须由用户自己登录。Windows 暂不读取百度网盘桌面客户端 Cookie；优先走 BaiduPCS-Go 已登录状态或 Chrome 网页登录状态。百度不可用时停止任务，不切本地 ASR。

## 默认规则

- 用户明确要下载视频或音频：默认放 `~/Downloads`。
- 转文稿过程里的临时视频、音频、字幕、状态：放 `<工作区>/_tmp/`。
- 最终文稿：放 `<工作区>/已校对/`。
- 转写引擎固定为百度网盘听记。
- 百度听记不可用时停止任务，不切本地 ASR。

## 安全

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
```

发布前运行：

```bash
python3 scripts/validate_package_safety.py
```

## README 和 evals 是干什么的

`SKILL.md` 是 Agent 调用 Skill 的核心。

`README.md` 是给人看的安装说明。Agent 平时不会自动读它。

`evals/` 是测试题，用来检查 Skill 是否会选错路线。日常调用可以不用；维护或发布前再看。
