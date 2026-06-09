#!/usr/bin/env python3
"""Validate video source research JSONL cards and transcript queues."""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from collections import Counter
from typing import Any
from urllib.parse import urlparse


DATE_RE = r"^\d{4}(-\d{2}(-\d{2})?)?$"
DATE_FIELDS = {"published_at", "event_date", "publication_date"}

REQUIRED_FIELDS = {
    "title",
    "url",
    "platform",
    "creator",
    "query_used",
    "why_collected",
    "threshold_status",
    "transcript_hint",
    "route_hint",
    "risk",
    "next_action",
}

QUEUE_REQUIRED_FIELDS = {
    "url",
    "platform",
    "title",
    "creator",
    "route_hint",
    "source_card_id",
    "priority",
}

ALLOWED_VALUES = {
    "platform": {"youtube", "bilibili", "douyin", "tiktok", "xiaoetong", "other"},
    "threshold_status": {"pass", "exception", "reject"},
    "transcript_hint": {"likely_available", "unknown", "unlikely", "not_applicable"},
    "route_hint": {
        "youtube_subtitle",
        "bilibili_manifest",
        "douyin_special",
        "xiaoetong_route",
        "inspect_first",
        "unknown",
    },
    "next_action": {"skip", "inspect", "transcribe"},
    "priority": {"normal", "high", "low"},
}

ROUTE_HINTS_BY_PLATFORM = {
    "youtube": {"youtube_subtitle", "inspect_first", "unknown"},
    "bilibili": {"bilibili_manifest", "inspect_first", "unknown"},
    "douyin": {"douyin_special", "inspect_first", "unknown"},
    "tiktok": {"douyin_special", "inspect_first", "unknown"},
    "xiaoetong": {"xiaoetong_route", "inspect_first", "unknown"},
    "other": {"inspect_first", "unknown"},
}


def is_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def validate_card(card: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    missing = sorted(REQUIRED_FIELDS - set(card))
    if missing:
        errors.append(f"missing required fields: {', '.join(missing)}")

    for field in REQUIRED_FIELDS & set(card):
        if not isinstance(card[field], str) or not card[field].strip():
            errors.append(f"{field} must be a non-empty string")

    if isinstance(card.get("url"), str) and not is_http_url(card["url"]):
        errors.append("url must be an http(s) URL")

    for field, allowed in ALLOWED_VALUES.items():
        value = card.get(field)
        if isinstance(value, str) and value not in allowed:
            errors.append(f"{field} must be one of: {', '.join(sorted(allowed))}")

    errors.extend(validate_route_hint(card))

    score = card.get("score")
    if score is not None and not isinstance(score, int):
        errors.append("score must be an integer when present")
    if isinstance(score, int) and not 0 <= score <= 100:
        errors.append("score must be between 0 and 100")

    breakdown = card.get("score_breakdown")
    if breakdown is not None and not isinstance(breakdown, dict):
        errors.append("score_breakdown must be an object when present")

    errors.extend(validate_date_fields(card))

    return errors


def validate_queue_item(item: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    missing = sorted(QUEUE_REQUIRED_FIELDS - set(item))
    if missing:
        errors.append(f"missing required fields: {', '.join(missing)}")

    for field in QUEUE_REQUIRED_FIELDS & set(item):
        if not isinstance(item[field], str) or not item[field].strip():
            errors.append(f"{field} must be a non-empty string")

    if isinstance(item.get("url"), str) and not is_http_url(item["url"]):
        errors.append("url must be an http(s) URL")

    for field in ("platform", "route_hint", "priority"):
        value = item.get(field)
        allowed = ALLOWED_VALUES[field]
        if isinstance(value, str) and value not in allowed:
            errors.append(f"{field} must be one of: {', '.join(sorted(allowed))}")

    errors.extend(validate_route_hint(item))

    errors.extend(validate_date_fields(item))

    return errors


def validate_date_fields(item: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for field in DATE_FIELDS & set(item):
        value = item[field]
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{field} must be a non-empty string when present")
        elif not re.fullmatch(DATE_RE, value.strip()):
            errors.append(f"{field} must use YYYY, YYYY-MM, or YYYY-MM-DD")
    if "date_type" in item and (
        not isinstance(item["date_type"], str) or not item["date_type"].strip()
    ):
        errors.append("date_type must be a non-empty string when present")
    return errors


def validate_route_hint(item: dict[str, Any]) -> list[str]:
    platform = item.get("platform")
    route_hint = item.get("route_hint")
    if not isinstance(platform, str) or not isinstance(route_hint, str):
        return []
    expected = ROUTE_HINTS_BY_PLATFORM.get(platform)
    if expected is None or route_hint in expected:
        return []
    return [
        "route_hint is inconsistent with platform "
        f"{platform}; expected one of: {', '.join(sorted(expected))}"
    ]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate source_cards.jsonl or transcript_queue.jsonl")
    parser.add_argument("jsonl", help="Path to a source cards or transcript queue JSONL file")
    parser.add_argument("--queue", action="store_true", help="Validate transcript queue items")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    path = pathlib.Path(args.jsonl)
    if not path.exists():
        print(f"missing file: {path}", file=sys.stderr)
        return 2

    errors: list[str] = []
    counts: Counter[str] = Counter()
    total = 0

    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        total += 1
        try:
            card = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"line {line_no}: invalid JSON: {exc.msg}")
            continue
        if not isinstance(card, dict):
            errors.append(f"line {line_no}: card must be a JSON object")
            continue
        item_errors = validate_queue_item(card) if args.queue else validate_card(card)
        if item_errors:
            errors.extend(f"line {line_no}: {error}" for error in item_errors)
        else:
            counts[f"platform:{card['platform']}"] += 1
            if args.queue:
                counts[f"priority:{card['priority']}"] += 1
            else:
                counts[f"next_action:{card['next_action']}"] += 1
                counts[f"threshold_status:{card['threshold_status']}"] += 1

    if total == 0:
        errors.append("file contains no transcript queue items" if args.queue else "file contains no source cards")

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    print(f"valid transcript queue items: {total}" if args.queue else f"valid source cards: {total}")
    for key, count in sorted(counts.items()):
        print(f"{key}={count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
