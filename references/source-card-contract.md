# Source Card 契约

用户按主题找视频并准备转文稿时，先产出 source cards 和 transcript queue。

source card 必要字段：

```json
{
  "id": "youtube-agent-memory-001",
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

`id` 推荐填写，便于 transcript queue 用 `source_card_id` 回指。当前校验脚本不强制 `id`，但公开找源任务应尽量填写。

source card 可选字段：

```json
{
  "published_at": "2026-05-20",
  "date_type": "发布时间",
  "duration": "00:42:10",
  "views": 120000,
  "likes": 3200,
  "favorites": 850,
  "coins": 120,
  "danmaku": 560,
  "comments": 210,
  "shares": 80,
  "channel_url": "https://www.youtube.com/@example",
  "channel_subscribers": 53000,
  "language": "en",
  "description_excerpt": "",
  "threshold_notes": "",
  "score": 82,
  "score_breakdown": {
    "relevance": 35,
    "source_quality": 17,
    "freshness": 12,
    "engagement": 10,
    "transcriptability": 8
  }
}
```

指标规则：

- 看得到就写，看不到就不要编。
- YouTube 通常能拿到播放量、发布时间、时长；点赞、频道订阅和字幕状态不一定稳定。
- Bilibili 可能拿到播放、点赞、投币、收藏、弹幕、评论，但搜索页和接口不一定都给全。
- Douyin/TikTok 的互动量波动大，发布时间和解析状态不稳定，只作参考。
- 小鹅通通常没有可用公开互动指标。
- 播放量、点赞、收藏、投币不能单独决定是否转写。
- 命中硬拒绝规则时，播放量再高也不进入队列。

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

transcript queue 可选字段：

```json
{
  "task_id": "agent-memory-2026-06-10",
  "query_used": "AI agent memory system tutorial",
  "published_at": "2026-05-20",
  "date_type": "发布时间",
  "transcript_hint": "likely_available",
  "language": "en",
  "notes": "基础门槛通过，等待转写后精筛。"
}
```

在项目根目录校验：

```bash
python3 scripts/validate_source_cards.py "~/Desktop/media to text/_tmp/<task-id>/source_cards.jsonl"
python3 scripts/validate_source_cards.py --queue "~/Desktop/media to text/_tmp/<task-id>/transcript_queue.jsonl"
```

平台和 route_hint 对应关系：

- YouTube：`youtube_subtitle`、`inspect_first`、`unknown`
- Bilibili：`bilibili_manifest`、`inspect_first`、`unknown`
- Douyin/TikTok：`douyin_special`、`inspect_first`、`unknown`
- 小鹅通：`xiaoetong_route`、`inspect_first`、`unknown`
- 其他：`inspect_first`、`unknown`

主动找源的完整确认、配额和筛选规则见：`video-source-research.md`。
