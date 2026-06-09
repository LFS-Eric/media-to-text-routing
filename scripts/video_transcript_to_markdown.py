#!/usr/bin/env python3
"""Convert a video transcript artifact into the project's final Markdown shape."""

from __future__ import annotations

import argparse
import json
import pathlib
import re
from typing import Any


INVALID_FILENAME_CHARS = r'[\\/:*?"<>|]'
TERM_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"英语法"), "英语语法"),
    (re.compile(r"一般的学者"), "一般的学习者"),
    (re.compile(r"叽里嘎啦|叽里旮旯|鸡里旮旯"), "犄角旮旯"),
    (re.compile(r"用了太久哈"), "用不了太久哈"),
    (re.compile(r"(?i)(一路|一个|一直|全是)end"), r"\1 and"),
    (re.compile(r"(?i)逗号一个and"), "逗号一个 and"),
    (re.compile(r"(?i)\bend到底\b"), "and 到底"),
    (re.compile(r"git\s*(?:hub|tub|tab)|gitub|gitab|github", re.I), "GitHub"),
    (re.compile(r"(?<![A-Za-z])git(?![A-Za-z])", re.I), "Git"),
    (re.compile(r"\bgitlab\b", re.I), "GitLab"),
    (re.compile(r"\bbitbucket\b", re.I), "Bitbucket"),
    (re.compile(r"\bcommit\b", re.I), "commit"),
    (re.compile(r"\brepository\b", re.I), "repository"),
    (re.compile(r"\bcodex\b", re.I), "Codex"),
    (re.compile(r"claude\s*code", re.I), "Claude Code"),
    (re.compile(r"\bopenclaw\b|\bclawdbot\b", re.I), "OpenClaw"),
    (re.compile(r"\bmcp\b", re.I), "MCP"),
    (re.compile(r"\bcli\b", re.I), "CLI"),
    (re.compile(r"\bapi\b", re.I), "API"),
    (re.compile(r"\bdocker\b", re.I), "Docker"),
    (re.compile(r"\bpodman\b", re.I), "Podman"),
    (re.compile(r"\bgemini\b", re.I), "Gemini"),
    (re.compile(r"\bdeepseek\b", re.I), "DeepSeek"),
    (re.compile(r"\bqwen\b", re.I), "Qwen"),
    (re.compile(r"\bn8n\b", re.I), "n8n"),
    (re.compile(r"\bagent\b", re.I), "Agent"),
    (re.compile(r"AA时代"), "AI时代"),
    (re.compile(r"\bA\s*I\b", re.I), "AI"),
]

FILLER_LINE = re.compile(r"^(?:啊|嗯|呃|呃，|嗯，|呃嗯|哈|OK，?|okay，?)$", re.I)
LEADING_FILLER = re.compile(r"^(?:(?:啊|嗯|呃|OK|okay)[，,]?)+", re.I)
SENTENCE_END = "。！？!?"


def join_transcript_fragments(lines: list[str]) -> list[str]:
    paragraphs: list[str] = []
    buffer = ""

    def flush() -> None:
        nonlocal buffer
        text = buffer.strip()
        if text:
            paragraphs.append(text)
        buffer = ""

    for line in lines:
        current = line.strip()
        if not current or FILLER_LINE.match(current):
            continue
        current = LEADING_FILLER.sub("", current).strip()
        current = current.replace("哈嗯", "哈").replace("啊嗯", "啊")
        if not current:
            continue
        if buffer:
            buffer += current
        else:
            buffer = current
        if current.endswith(tuple(SENTENCE_END)) or len(buffer) >= 260:
            flush()
    flush()
    return paragraphs


def safe_filename(title: str) -> str:
    name = re.sub(INVALID_FILENAME_CHARS, "_", title).strip()
    name = re.sub(r"\s+", " ", name)
    return name[:180] or "untitled"


def read_transcript(path: pathlib.Path) -> str:
    if path.suffix.lower() == ".json":
        payload: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload.get("segments"), list):
            return "\n".join(
                str(item.get("text", "")).strip()
                for item in payload["segments"]
                if isinstance(item, dict) and str(item.get("text", "")).strip()
            )
        if isinstance(payload.get("text"), str):
            return payload["text"].strip()
    return path.read_text(encoding="utf-8").strip()


def normalize_body(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    normalized: list[str] = []
    for line in lines:
        current = line
        for pattern, replacement in TERM_REPLACEMENTS:
            current = pattern.sub(replacement, current)
        normalized.append(current)
    paragraphs = join_transcript_fragments(normalized)
    body = "\n\n".join(paragraphs).strip()
    body = body.replace("你就有了。\n\n自己的语法体系", "你就有了自己的语法体系")
    return body + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build final Markdown for a platform video.")
    parser.add_argument("--transcript", required=True, help="Transcript .json or .txt path")
    parser.add_argument("--source", required=True, help="Source platform name")
    parser.add_argument("--link", required=True, help="Original video link")
    parser.add_argument("--title", required=True, help="Video title")
    parser.add_argument("--method", required=True, help="Transcript route used")
    parser.add_argument("--content-date", help="Original content date, preferably YYYY-MM-DD")
    parser.add_argument("--date-type", default="发布时间", help="Meaning of --content-date")
    parser.add_argument("--output-dir", default="已校对/视频", help="Final Markdown directory")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    transcript = pathlib.Path(args.transcript).expanduser().resolve()
    output_dir = pathlib.Path(args.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    body = normalize_body(read_transcript(transcript))
    output = output_dir / f"{safe_filename(args.title)}.md"
    date_block = ""
    if args.content_date:
        date_block = f"内容日期：{args.content_date}\n日期类型：{args.date_type}\n"
    markdown = (
        f"来源：{args.source}\n"
        f"链接：{args.link}\n"
        f"{date_block}"
        f"转写方式：{args.method}\n\n"
        f"# {args.title}\n\n"
        f"{body}"
    )
    output.write_text(markdown, encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
