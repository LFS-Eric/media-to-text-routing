#!/usr/bin/env python3
"""Run an already-installed local ASR engine without downloading models."""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


ASR_PYTHON = Path.home() / ".venvs" / "asr" / "bin" / "python"
HF_CACHE = Path.home() / ".cache" / "huggingface" / "hub"
MODELSCOPE = Path.home() / ".cache" / "modelscope" / "hub" / "models"
MLX_MODEL_ORDER = (
    "models--mlx-community--whisper-large-v3-turbo-q4",
    "models--mlx-community--whisper-large-v3-mlx",
    "models--mlx-community--whisper-medium-mlx",
    "models--mlx-community--whisper-small-mlx",
    "models--mlx-community--whisper-base-mlx",
)
FUNASR_MODELS = {
    "model": MODELSCOPE / "iic" / "speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch",
    "vad_model": MODELSCOPE / "iic" / "speech_fsmn_vad_zh-cn-16k-common-pytorch",
    "punc_model": MODELSCOPE / "iic" / "punc_ct-transformer_cn-en-common-vocab471067-large",
}


@dataclass
class Segment:
    index: int
    start: float
    end: float
    text: str


def latest_snapshot(root: Path) -> Path | None:
    snapshots = root / "snapshots"
    if not snapshots.is_dir():
        return None
    candidates = [p for p in snapshots.iterdir() if p.is_dir()]
    return max(candidates, key=lambda p: p.stat().st_mtime) if candidates else None


def find_mlx_model() -> Path | None:
    for name in MLX_MODEL_ORDER:
        snapshot = latest_snapshot(HF_CACHE / name)
        if snapshot and (snapshot / "config.json").exists() and any(
            (snapshot / weight).exists() for weight in ("weights.npz", "weights.safetensors")
        ):
            return snapshot
    return None


def funasr_available() -> bool:
    return all(path.is_dir() and (path / "configuration.json").exists() for path in FUNASR_MODELS.values())


def choose_engine(requested: str) -> tuple[str, Path | None]:
    mlx_model = find_mlx_model()
    if requested in {"auto", "mlx"} and mlx_model:
        return "mlx", mlx_model
    if requested in {"auto", "funasr"} and funasr_available():
        return "funasr", None
    raise SystemExit(
        "没有找到可离线使用的本地 ASR 模型。不会自动下载模型；请检查 ~/.venvs/asr 和现有模型缓存。"
    )


def transcribe_mlx(media: Path, model: Path, language: str | None) -> list[Segment]:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import mlx_whisper

    kwargs = {"path_or_hf_repo": str(model), "verbose": False}
    if language:
        kwargs["language"] = language
    result = mlx_whisper.transcribe(str(media), **kwargs)
    return [
        Segment(i + 1, float(row.get("start", 0)), float(row.get("end", 0)), str(row.get("text", "")).strip())
        for i, row in enumerate(result.get("segments") or [])
        if str(row.get("text", "")).strip()
    ]


def transcribe_funasr(media: Path) -> list[Segment]:
    os.environ["MODELSCOPE_OFFLINE"] = "1"
    from funasr import AutoModel

    model = AutoModel(**{key: str(path) for key, path in FUNASR_MODELS.items()}, disable_update=True)
    rows = model.generate(input=str(media), batch_size_s=300)
    text = "\n".join(str(row.get("text", "")).strip() for row in rows if row.get("text")).strip()
    return [Segment(1, 0.0, 0.0, text)] if text else []


def timestamp(seconds: float, srt: bool = False) -> str:
    millis = int(round(seconds * 1000))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    sep = "," if srt else "."
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{sep}{millis:03d}"


def write_outputs(segments: list[Segment], output_stem: Path, formats: list[str], engine: str) -> list[Path]:
    written: list[Path] = []
    for fmt in formats:
        path = output_stem.with_suffix(f".{fmt}")
        if fmt == "txt":
            body = "\n".join(row.text for row in segments) + "\n"
        elif fmt in {"srt", "vtt"}:
            if engine == "funasr":
                raise SystemExit("当前 FunASR 结果没有可靠分段时间戳，只支持 TXT/JSON；SRT/VTT 请使用已有 MLX Whisper 模型。")
            if fmt == "vtt":
                body = "WEBVTT\n\n" + "\n\n".join(
                    f"{timestamp(row.start)} --> {timestamp(row.end)}\n{row.text}" for row in segments
                ) + "\n"
                path.write_text(body, encoding="utf-8")
                written.append(path)
                continue
            body = "\n\n".join(
                f"{row.index}\n{timestamp(row.start, True)} --> {timestamp(row.end, True)}\n{row.text}"
                for row in segments
            ) + "\n"
        elif fmt == "json":
            body = json.dumps({"engine": engine, "segments": [asdict(row) for row in segments]}, ensure_ascii=False, indent=2) + "\n"
        else:
            raise SystemExit(f"不支持的格式：{fmt}")
        path.write_text(body, encoding="utf-8")
        written.append(path)
    return written


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="用本机既有模型生成一次性 TXT/SRT；绝不下载模型。")
    parser.add_argument("media", type=Path)
    parser.add_argument("--engine", choices=("auto", "mlx", "funasr"), default="auto")
    parser.add_argument("--language")
    parser.add_argument("--formats", default="txt", help="逗号分隔：txt,srt,vtt,json")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--doctor", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not ASR_PYTHON.is_file():
        raise SystemExit("本地 ASR 环境不存在：~/.venvs/asr/bin/python。请恢复既有 ASR venv；不会自动安装依赖。")
    engine, model = choose_engine(args.engine)
    if args.doctor:
        print(json.dumps({"python": str(ASR_PYTHON), "engine": engine, "model": str(model) if model else "local-modelscope"}, ensure_ascii=False))
        return 0
    media = args.media.expanduser().resolve()
    if not media.is_file():
        raise SystemExit(f"媒体文件不存在：{media}")
    output_dir = (args.output_dir or media.parent).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    formats = [part.strip() for part in args.formats.split(",") if part.strip()]
    bad = sorted(set(formats) - {"txt", "srt", "vtt", "json"})
    if bad:
        raise SystemExit(f"不支持的格式：{', '.join(bad)}")
    if engine == "funasr" and set(formats) & {"srt", "vtt"}:
        raise SystemExit("当前 FunASR 结果没有可靠分段时间戳，只支持 TXT/JSON；SRT/VTT 请使用已有 MLX Whisper 模型。")
    segments = transcribe_mlx(media, model, args.language) if engine == "mlx" and model else transcribe_funasr(media)
    if not segments:
        raise SystemExit("本地 ASR 没有返回可用文字。")
    for path in write_outputs(segments, output_dir / media.stem, formats, engine):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
