# 路径规则

media-to-text-routing 是长期工作流，不是一次性线程交付。无论当前 Codex / Claude Code 线程的工作目录在哪里，默认都使用本 Skill 的长期工作区。

## 默认路径

配置文件：

```text
~/.media-to-text-routing/config.json
```

默认值：

```text
workspace_root: ~/Desktop/media to text
tmp_root: ~/Desktop/media to text/_tmp
final_video_root: ~/Desktop/media to text/已校对/视频
final_recording_root: ~/Desktop/media to text/已校对/录音
download_root: ~/Downloads
```

脚本必须通过 `scripts/mtr_config.py` 读取这些路径，不要自己在当前线程目录里临时决定路径。

## 最终产物

最终阅读资产只放：

```text
~/Desktop/media to text/已校对/视频/
~/Desktop/media to text/已校对/录音/
```

如果用户明确指定其他 vault 或输出目录，按用户指定。

## 中间产物

所有转文稿相关中间产物默认都放：

```text
~/Desktop/media to text/_tmp/<task-id>/
```

包括：

```text
search_brief.md
search_queries.jsonl
scout_results_*.jsonl
source_cards.jsonl
transcript_queue.jsonl
manifest*.jsonl
metadata/
media/
audio/
subtitles/
raw_transcripts/
baidu snapshots
status json
audit logs
```

不要默认写到当前 Codex 线程的：

```text
work/
outputs/
当前 cwd 下的 _tmp/
```

## 只下载任务

如果用户明确说只是下载或临时保存媒体文件，默认放：

```text
~/Downloads
```

不要升级成转文稿项目。

## 例外

只有用户明确说：

```text
这是临时测试，不要进长期工作区。
```

才允许使用当前线程的 `work/` 和 `outputs/`。

即便使用线程目录，也要在最终回复里说明实际路径。

## 验收

任务完成前检查：

- 最终 Markdown 是否在 `final_video_root` 或 `final_recording_root`。
- `source_cards.jsonl`、`transcript_queue.jsonl`、manifest、audit 和状态文件是否在 `tmp_root/<task-id>/`。
- 当前线程目录里是否遗留了应该归入 `tmp_root` 的过程文件。
- 如有遗留，移动或说明原因。
