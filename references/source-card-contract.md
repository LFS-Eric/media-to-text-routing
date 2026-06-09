# Source Card 契约

用户按主题找视频并准备转文稿时，先产出 source cards 和 transcript queue。

source card 必要字段：

```json
{
  "title": "",
  "url": "",
  "platform": "youtube|bilibili|douyin|tiktok|xiaoetong|other",
  "creator": "",
  "query_used": "",
  "why_collected": "",
  "threshold_status": "pass|exception|reject",
  "transcript_hint": "likely_available|unknown|unlikely|not_applicable",
  "route_hint": "youtube_subtitle|bilibili_manifest|douyin_special|xiaoetong_route|inspect_first|unknown",
  "risk": "",
  "next_action": "skip|inspect|transcribe"
}
```

transcript queue 必要字段：

```json
{
  "url": "",
  "platform": "",
  "title": "",
  "creator": "",
  "route_hint": "",
  "source_card_id": "",
  "priority": "normal|high|low"
}
```

在项目根目录校验：

```bash
python3 scripts/validate_source_cards.py _tmp/<task-id>/source_cards.jsonl
python3 scripts/validate_source_cards.py --queue _tmp/<task-id>/transcript_queue.jsonl
```

平台和 route_hint 对应关系：

- YouTube：`youtube_subtitle`、`inspect_first`、`unknown`
- Bilibili：`bilibili_manifest`、`inspect_first`、`unknown`
- Douyin/TikTok：`douyin_special`、`inspect_first`、`unknown`
- 小鹅通：`xiaoetong_route`、`inspect_first`、`unknown`
- 其他：`inspect_first`、`unknown`
