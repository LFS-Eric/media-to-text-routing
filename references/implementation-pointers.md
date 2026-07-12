# 实现入口

Skill 根目录：

```text
~/.codex/skills/media-to-text-routing
```

常用入口：

```text
scripts/mtr_platform.py
scripts/mtr_config.py
scripts/youtube_subtitle_pipeline.py
scripts/baidu_listennote_pipeline.py
scripts/bilibili_pipeline.py
scripts/douyin_batch_to_markdown.py
scripts/validate_source_cards.py
scripts/video_transcript_to_markdown.py
references/route-table.md
references/source-card-contract.md
references/path-policy.md
```

常用检查：

```bash
python3 scripts/doctor.py
python3 scripts/youtube_subtitle_pipeline.py --help
python3 scripts/baidu_listennote_pipeline.py doctor
python3 scripts/bilibili_pipeline.py --help
python3 scripts/douyin_batch_to_markdown.py --help
```

不再依赖旧项目目录。输出目录由 `~/.media-to-text-routing/config.json` 决定。

平台差异只放在 `scripts/mtr_platform.py` 和 `scripts/mtr_config.py`，不要在业务脚本里继续写死 `bin/python`、`Scripts/python.exe`、`/Users/...` 或 `C:\Users\...`。

新线程里不要把当前 cwd、`work/` 或 `outputs/` 当默认任务工作区。所有过程文件必须通过 `mtr_config.tmp_root()` 进入长期 `_tmp/<task-id>/`，最终 Markdown 通过 `final_video_root()` 或 `final_recording_root()` 落到 `已校对/`。

Windows 当前只承诺 Windows 11 + Python 3.10+ + Chrome + ffmpeg + 百度网盘可用登录态。不要把它描述成全 Windows 通用。

不要打包：

```text
_tmp/
已校对/
audio_cache/
transcripts/
browser_session/
.venv*/
Cookies
Login Data
*.m4a, *.mp4, *.mp3, *.wav
```
