import argparse
import importlib.util
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


download = load("download_media", ROOT / "scripts" / "download_media.py")
local_asr = load("local_asr", ROOT / "scripts" / "local_asr.py")


def args(**overrides):
    values = dict(output_dir=Path("/tmp/out"), filename=None, format=download.DEFAULT_FORMAT,
                  playlist=False, cookies_from_browser=None, simulate=False, url="https://example.com/video")
    values.update(overrides)
    return argparse.Namespace(**values)


def test_single_video_is_default():
    cmd = download.build_command(args(), Path("/tmp/yt-dlp"), "/tmp/ffmpeg")
    assert "--no-playlist" in cmd and "--yes-playlist" not in cmd
    assert cmd[cmd.index("--merge-output-format") + 1] == "mp4"


def test_playlist_uses_unique_default_template_and_cookie():
    cmd = download.build_command(args(playlist=True, cookies_from_browser="chrome", filename=None), Path("/tmp/yt-dlp"), None)
    assert "--yes-playlist" in cmd and "--no-playlist" not in cmd
    assert cmd[cmd.index("--cookies-from-browser") + 1] == "chrome"
    assert "%(id)s" in cmd[cmd.index("--output") + 1]


def test_playlist_rejects_single_filename_to_prevent_overwrite():
    try:
        download.build_command(args(playlist=True, filename="同名"), Path("/tmp/yt-dlp"), None)
    except SystemExit as exc:
        assert "覆盖" in str(exc)
    else:
        raise AssertionError("playlist + filename must be rejected")


def test_basic_formats_are_strict():
    assert download.validate_basic_formats("txt,srt") == {"txt", "srt"}
    for bad in ("", "vtt", "json", "txt,vtt", "typo"):
        try:
            download.validate_basic_formats(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"format must fail: {bad}")


def test_playlist_basic_transcript_is_rejected():
    selected = args(playlist=True, basic_transcript=True)
    try:
        download.validate_mode_combinations(selected)
    except ValueError as exc:
        assert "逐条 URL" in str(exc)
    else:
        raise AssertionError("playlist basic transcript must fail")


def test_douyin_detection():
    assert download.is_douyin("https://v.douyin.com/abc/")
    assert not download.is_douyin("https://youtube.com/watch?v=x")


def test_local_asr_finds_existing_offline_engine():
    engine, model = local_asr.choose_engine("auto")
    assert engine in {"mlx", "funasr"}
    if engine == "mlx":
        assert model and (model / "config.json").is_file()


def test_funasr_refuses_timed_subtitles_without_timestamps():
    with tempfile.TemporaryDirectory() as tmp:
        try:
            local_asr.write_outputs([local_asr.Segment(1, 0, 0, "文字")], Path(tmp) / "out", ["srt"], "funasr")
        except SystemExit as exc:
            assert "只支持 TXT/JSON" in str(exc)
        else:
            raise AssertionError("FunASR must not emit fake SRT timestamps")


def test_basic_transcript_prefers_platform_subtitles():
    original_run = download.subprocess.run
    try:
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "video.mp4"
            media.write_bytes(b"video")

            def fake_run(cmd, **kwargs):
                tmpdir = Path(cmd[cmd.index("--paths") + 1])
                (tmpdir / "subtitle.zh.srt").write_text(
                    "1\n00:00:00,000 --> 00:00:01,000\n平台字幕\n", encoding="utf-8"
                )
                return type("Result", (), {"returncode": 0})()

            download.subprocess.run = fake_run
            selected = args(transcript_formats="txt,srt")
            assert download.try_platform_subtitles(selected, Path("/tmp/yt-dlp"), media)
            assert media.with_suffix(".txt").read_text(encoding="utf-8") == "平台字幕\n"
            assert media.with_suffix(".srt").is_file()
    finally:
        download.subprocess.run = original_run


if __name__ == "__main__":
    test_single_video_is_default()
    test_playlist_uses_unique_default_template_and_cookie()
    test_playlist_rejects_single_filename_to_prevent_overwrite()
    test_basic_formats_are_strict()
    test_playlist_basic_transcript_is_rejected()
    test_douyin_detection()
    test_local_asr_finds_existing_offline_engine()
    test_funasr_refuses_timed_subtitles_without_timestamps()
    test_basic_transcript_prefers_platform_subtitles()
    print("media download tests passed")
