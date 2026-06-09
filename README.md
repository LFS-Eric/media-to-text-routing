# media-to-text-routing

Agent Skill for turning audio and video into durable text assets.

This Skill routes media-to-text work across YouTube, Bilibili, Douyin, Xiaoetong, and local recordings. It is designed to produce readable Markdown transcripts, and for local recordings can also preserve timestamped JSONL.

The default transcription route is Baidu Netdisk Listen Note. If Baidu Listen Note is unavailable, the workflow stops instead of falling back to local ASR.

## Supported Agents

This repository can be installed as a Skill for:

- Codex
- Claude Code

Install locations:

```text
Codex:       ~/.codex/skills/media-to-text-routing/SKILL.md
Claude Code: ~/.claude/skills/media-to-text-routing/SKILL.md
```

## Ask Your Agent To Install It

You can give this prompt to Codex or Claude Code:

```text
Install the Agent Skill from https://github.com/LFS-Eric/media-to-text-routing.

Use the correct local skills directory for this agent:
- Codex: ~/.codex/skills/media-to-text-routing
- Claude Code: ~/.claude/skills/media-to-text-routing

After installation, run scripts/setup.py and scripts/doctor.py.
Do not commit or print any cookies, tokens, browser sessions, local media files, or private config.
```

## Manual Installation

Codex:

```bash
git clone https://github.com/LFS-Eric/media-to-text-routing.git
mkdir -p ~/.codex/skills
cp -R media-to-text-routing ~/.codex/skills/media-to-text-routing
python3 ~/.codex/skills/media-to-text-routing/scripts/setup.py
python3 ~/.codex/skills/media-to-text-routing/scripts/doctor.py
```

Claude Code:

```bash
git clone https://github.com/LFS-Eric/media-to-text-routing.git
mkdir -p ~/.claude/skills
cp -R media-to-text-routing ~/.claude/skills/media-to-text-routing
python3 ~/.claude/skills/media-to-text-routing/scripts/setup.py
python3 ~/.claude/skills/media-to-text-routing/scripts/doctor.py
```

Windows users can try:

```powershell
py -3.11 scripts/setup.py
py -3.11 scripts/doctor.py
```

## Requirements

Verified environment:

```text
macOS + Python 3.10+ + ffmpeg + Baidu Netdisk login
```

Windows support is currently limited to:

```text
Windows 11 + Python 3.10+ + Chrome + ffmpeg + Baidu Netdisk login
```

Install ffmpeg if missing:

```bash
# macOS
brew install ffmpeg
```

```powershell
# Windows
winget install Gyan.FFmpeg
```

`setup.py` installs Python dependencies such as `yt-dlp` into the Skill's local `.venv`.

## Workspace Layout

The default workspace is:

```text
~/Desktop/media to text/
├── _tmp/
└── 已校对/
    ├── 视频/
    └── 录音/
```

Private local configuration is stored at:

```text
~/.media-to-text-routing/config.json
```

This file is not committed. Use `config.example.json` as the public template.

## Routing Rules

- Download-only requests save media to `~/Downloads`.
- Transcript workflows place temporary media and intermediate files under `<workspace>/_tmp/`.
- Final text assets go under `<workspace>/已校对/`.
- Baidu Netdisk Listen Note is the only transcription engine.
- If Baidu Listen Note cannot run, stop and explain the blocker.
- Do not use Whisper, faster-whisper, MLX Whisper, or other local ASR as fallback.

## Validation

Run before use:

```bash
python3 scripts/setup.py
python3 scripts/doctor.py
```

Run before publishing changes:

```bash
python3 scripts/validate_package_safety.py
python3 -m py_compile scripts/*.py
```

## Safety

Do not commit:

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

Baidu Netdisk login must be completed by the local user. Do not paste cookies, passwords, tokens, or browser session data into chat, code, logs, or public files.

## License Notes

The vendored Douyin client pieces are kept under `vendor/douyin-downloader/` with their original MIT license. Optional upstream components unrelated to this Skill, including local transcription utilities, server code, tests, and media assets, are intentionally excluded.
