#!/usr/bin/env python3
"""Deterministic media downloader for media-to-text-routing."""

from __future__ import annotations

import argparse
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

from mtr_config import load_config
from mtr_platform import config_path, default_download_root, venv_executable, venv_python

DEFAULT_FORMAT = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
YTDLP = pathlib.Path(__file__).with_name("yt_dlp_wrapper.py")
SUBTITLE_LANGS = "zh-Hans,zh-Hant,zh,en.*,en"


def is_douyin(url: str) -> bool:
    return "douyin.com" in url or "iesdouyin.com" in url


def template(filename: str | None) -> str:
    return f"{pathlib.Path(filename).stem}.%(ext)s" if filename else "%(title).200B [%(id)s].%(ext)s"


def build_command(args: argparse.Namespace, ytdlp: pathlib.Path, ffmpeg: str | None) -> list[str]:
    if args.playlist and args.filename:
        raise SystemExit("--playlist 不能与单一 --filename 组合，以免多条视频互相覆盖；请省略 --filename 使用含视频 ID 的默认模板。")
    cmd = [str(ytdlp), "--paths", str(args.output_dir), "--output", template(args.filename),
           "--format", args.format, "--merge-output-format", "mp4", "--print", "after_move:filepath"]
    cmd.append("--yes-playlist" if args.playlist else "--no-playlist")
    if args.cookies_from_browser:
        cmd += ["--cookies-from-browser", args.cookies_from_browser]
    if ffmpeg:
        cmd += ["--ffmpeg-location", ffmpeg]
    if args.simulate:
        cmd += ["--simulate", "--dump-single-json"]
    cmd.append(args.url)
    return cmd


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="下载公开视频；默认单条并保存到 ~/Downloads。")
    parser.add_argument("url")
    parser.add_argument("--output-dir", type=pathlib.Path)
    parser.add_argument("--filename")
    parser.add_argument("--playlist", action="store_true")
    parser.add_argument("--cookies-from-browser")
    parser.add_argument("--format", help="yt-dlp 格式表达式；抖音专用 fallback 不支持此选项。")
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--basic-transcript", action="store_true", help="下载后生成一次性 TXT；不是长期成稿。")
    parser.add_argument("--transcript-formats", default="txt")
    parser.add_argument("--language")
    return parser.parse_args()


def validate_basic_formats(raw: str) -> set[str]:
    formats = {part.strip().lower() for part in raw.split(",") if part.strip()}
    if not formats or not formats <= {"txt", "srt"}:
        raise ValueError("--transcript-formats 只允许非空的 txt,srt；其他格式未在基础转录路径实现。")
    return formats


def validate_mode_combinations(args: argparse.Namespace) -> None:
    if args.playlist and args.basic_transcript:
        raise ValueError("--playlist 不能与 --basic-transcript 组合；请逐条 URL 转录。")


def subtitle_text(path: pathlib.Path) -> str:
    rows: list[str] = []
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line or line == "WEBVTT" or "-->" in line or line.isdigit():
            continue
        if line.startswith(("NOTE", "STYLE", "REGION", "Kind:", "Language:")):
            continue
        clean = re.sub(r"<[^>]+>", "", line).replace("&nbsp;", " ").strip()
        if clean and (not rows or rows[-1] != clean):
            rows.append(clean)
    return "\n".join(rows) + ("\n" if rows else "")


def try_platform_subtitles(args: argparse.Namespace, ytdlp: pathlib.Path, media: pathlib.Path) -> bool:
    with tempfile.TemporaryDirectory(prefix="mtr-subs-") as tmp:
        tmpdir = pathlib.Path(tmp)
        cmd = [str(ytdlp), "--skip-download", "--ignore-no-formats-error", "--write-subs", "--write-auto-subs",
               "--sub-langs", SUBTITLE_LANGS, "--convert-subs", "srt", "--paths", str(tmpdir),
               "--output", "subtitle.%(ext)s", "--no-playlist"]
        if args.cookies_from_browser:
            cmd += ["--cookies-from-browser", args.cookies_from_browser]
        cmd.append(args.url)
        result = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if result.returncode:
            return False
        subtitles = list(tmpdir.glob("subtitle.*.srt")) + list(tmpdir.glob("subtitle.srt"))
        if not subtitles:
            return False
        requested = [part.replace(".*", "").lower() for part in SUBTITLE_LANGS.split(",")]
        source = min(subtitles, key=lambda p: next((i for i, lang in enumerate(requested) if f".{lang}." in p.name.lower()), len(requested)))
        formats = {part.strip().lower() for part in args.transcript_formats.split(",") if part.strip()}
        if "txt" in formats:
            media.with_suffix(".txt").write_text(subtitle_text(source), encoding="utf-8")
            print(media.with_suffix(".txt"))
        if "srt" in formats:
            shutil.copy2(source, media.with_suffix(".srt"))
            print(media.with_suffix(".srt"))
        return True


def main() -> int:
    args = parse_args()
    try:
        validate_basic_formats(args.transcript_formats)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    try:
        validate_mode_combinations(args)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    cfg = load_config(config_path())
    args.output_dir = (args.output_dir or pathlib.Path(cfg.get("download_root") or default_download_root())).expanduser().resolve()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    if args.playlist and args.filename:
        raise SystemExit("--playlist 不能与 --filename 组合，以免覆盖。")
    if is_douyin(args.url):
        unsupported = []
        if args.playlist: unsupported.append("--playlist")
        if args.format: unsupported.append("--format")
        if args.simulate: unsupported.append("--simulate")
        if unsupported:
            raise SystemExit(f"抖音专用 fallback 不支持：{', '.join(unsupported)}")
        profile = "Default"
        if args.cookies_from_browser and args.cookies_from_browser.startswith("chrome:"):
            profile = args.cookies_from_browser.split(":", 1)[1] or "Default"
        cmd = [str(venv_python()), str(pathlib.Path(__file__).with_name("douyin_download.py")), args.url,
               "--output-dir", str(args.output_dir), "--chrome-profile", profile]
        if args.filename:
            cmd += ["--filename", args.filename]
    else:
        ytdlp = YTDLP
        if not ytdlp.exists():
            raise SystemExit("缺少 Skill 既有 yt-dlp 环境；请先运行 scripts/setup.py。")
        ffmpeg = str(venv_executable("ffmpeg")) if venv_executable("ffmpeg").exists() else shutil.which("ffmpeg")
        args.format = args.format or DEFAULT_FORMAT
        cmd = build_command(args, ytdlp, ffmpeg)
    result = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=None, check=False)
    if result.returncode:
        return result.returncode
    print(result.stdout, end="")
    if args.basic_transcript and not args.simulate:
        paths = [pathlib.Path(line.strip()) for line in result.stdout.splitlines() if pathlib.Path(line.strip()).is_file()]
        for media in paths:
            ytdlp = YTDLP
            if ytdlp.exists() and try_platform_subtitles(args, ytdlp, media):
                continue
            asr_python = pathlib.Path.home() / ".venvs" / "asr" / "bin" / "python"
            if not asr_python.is_file():
                raise SystemExit("本地 ASR 环境不存在：~/.venvs/asr/bin/python。请恢复既有环境；不会自动安装。")
            local_cmd = [str(asr_python),
                         str(pathlib.Path(__file__).with_name("local_asr.py")), str(media),
                         "--formats", args.transcript_formats]
            if args.language:
                local_cmd += ["--language", args.language]
            subprocess.run(local_cmd, check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
