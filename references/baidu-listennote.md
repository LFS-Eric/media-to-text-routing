# 百度网盘听记边界

中文长音频、本地视频、小鹅通、中文平台无可用字幕视频，默认优先考虑百度网盘听记。

## 稳定入口

优先用：

```bash
python3 ~/.codex/skills/media-to-text-routing/scripts/baidu_listennote_pipeline.py doctor
python3 ~/.codex/skills/media-to-text-routing/scripts/baidu_listennote_pipeline.py --use-app-cookies run-netdisk "/path/to/media"
```

需要换后端时：

```bash
BAIDU_LISTENNOTE_SCRIPT=/path/to/baidu_listennote_pipeline.py python3 scripts/baidu_listennote_pipeline.py doctor
```

## 授权

读取本机百度网盘 App 登录态并上传派生音频前，需要用户明确授权。当前 macOS 支持 `BaiduNetdisk.app` 登录态；Windows 暂不承诺读取百度网盘桌面客户端 Cookie。

不要让用户粘贴 Cookie、BDUSS、STOKEN、密码或 token。

## 媒体处理

优先上传轻量语音音频，不上传完整视频：

```bash
ffmpeg -y -i "$input_video" -vn -ac 1 -ar 24000 -c:a aac -b:a 64k "$output_audio"
```

平台视频进入百度前，临时音频文件名要先转成 ASCII 安全名，避免 emoji、中文标点、超长标题导致网盘创建文件失败。最终 Markdown 标题仍保留原视频标题。

批量脚本的百度上传模式只用 `pcs`。未安装 `BaiduPCS-Go`、PCS 未登录或 PCS meta 解析失败时，不自动退回 web，而是记录百度失败并进入既有本地 ASR fallback。`web` 只作为显式手动诊断通道。

`HTTP 500`、`HTTP 408`、`finished=0.5` 可能只是百度侧抖动。先重试或继续轮询，不要立刻判路线失败。

## 输出

后端常见输出：

```text
transcripts/<source>/
├── baidu_netdisk_listennote_result.json
├── <source>_raw.md
├── <source>.md
└── <source>.jsonl
```

这些不是最终交付。最终 Markdown / JSONL 要复制或归一到 `已校对/` 或用户指定目录。
