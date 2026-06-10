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

## 可选：启用 subagents

subagents 不是必需项。普通转文稿、下载和校对不需要启用它们。

只有主动找源任务可能用到 subagents，例如“帮我找一批某主题视频并转文稿”。即使已经安装 subagents，Agent 也必须先问你是否允许调用；你没有确认时，不应自动调用。

Claude Code：

```bash
mkdir -p ~/.claude/agents
cp agent-adapters/claude/.claude/agents/video-source-scout.md ~/.claude/agents/
cp agent-adapters/claude/.claude/agents/source-auditor.md ~/.claude/agents/
cp agent-adapters/claude/.claude/agents/verifier.md ~/.claude/agents/
```

Codex：

```bash
mkdir -p ~/.codex/agents
cp agent-adapters/codex/.codex/agents/video-source-scout.toml ~/.codex/agents/
cp agent-adapters/codex/.codex/agents/source-auditor.toml ~/.codex/agents/
cp agent-adapters/codex/.codex/agents/verifier.toml ~/.codex/agents/
```

默认建议先启用：

```text
video-source-scout
source-auditor
verifier
```

高级场景再启用：

```text
implementation-worker
knowledge-indexer
```

高级 agent 文件也在 `agent-adapters/` 里，可以按需复制。

复制或修改 subagent 文件后，重启当前 Agent 会话，让新配置生效。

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

这个 Skill 是长期工作流，不默认使用当前 Codex / Claude Code 线程的 `work/` 或 `outputs/` 作为任务目录。除非用户明确说只是临时测试，否则：

```text
过程文件：~/Desktop/media to text/_tmp/<task-id>/
最终文稿：~/Desktop/media to text/已校对/
```

## 路由规则

- 只下载、不转文稿的任务，默认把媒体保存到 `~/Downloads`。
- 转文稿任务里的临时视频、音频、字幕和状态文件，放到 `<工作区>/_tmp/`。
- 最终文字资产放到 `<工作区>/已校对/`。
- 转写引擎固定为百度网盘听记。
- 百度听记不可用时，停止任务并说明卡点。
- 不使用 Whisper、faster-whisper、MLX Whisper 或其他本地 ASR 作为备用路线。
- YouTube 等公开来源如果字幕复制受限，不要直接停止；改走临时音频和百度网盘听记。百度听记也不可用时才停止。

最终 Markdown 需要按 `references/proofreading-rules.md` 清洗校对：修正明显转写错误、术语、断句和无意义口癖，但不改写原意、不扩写、不用摘要替代正文。

## 主动找源

如果用户只给主题，例如“帮我找一批 AI Agent 记忆系统视频并转文稿”，Skill 会先要求确认：

- 最终要转写多少条
- YouTube、Bilibili、Douyin/TikTok 等平台各找多少
- 时间范围和语言范围
- 视频播放量门槛
- 账号粉丝或订阅量门槛
- 是否排除搬运合集、营销卖课号、低质批量内容
- 是否允许调用 subagents 并行找源

缺少任意一项时，Agent 应先要求用户补齐或确认推荐值，不能直接开始搜索。

找源阶段只产出 `source_cards.jsonl` 和 `transcript_queue.jsonl`，不下载、不转写。队列通过校验后，再按平台进入转文稿路线。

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

本 Skill 使用 MIT License，见 `LICENSE`。

`vendor/douyin-downloader/` 中保留了抖音 API 客户端所需的最小代码，并保留其原 MIT license。和本 Skill 无关的上游可选组件，例如本地转写工具、服务端代码、测试和媒体素材，已经排除。
