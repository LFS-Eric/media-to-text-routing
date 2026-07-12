# 与 Agent Reach 的找源交接

媒体领域固定按母问题分工：

- `agent-reach` 回答“网上有什么、哪条值得选”，负责搜索、平台元数据、评论、频道信息，以及调研阶段临时读取字幕。
- `media-to-text-routing` 回答“如何取得选定媒体并交付什么”，负责本地媒体、字幕文件、基础 TXT/SRT、长期 Markdown/JSONL。

只给主题时，先调用 Agent Reach。Bilibili 发现优先用其当前 `bili-cli/OpenCLI` 路线；Media to Text 不维护第二套主题搜索。

最小交接物是一个确定 URL。批量任务使用 `source_cards.jsonl` 与 `transcript_queue.jsonl`，格式见 `source-card-contract.md`。Agent Reach 可以把临时字幕留在 `/tmp`，但用户要求保存、下载、校对或长期加工时必须重新进入 Media to Text 的正式任务目录。

组合需求不中断成两个用户任务：Agent Reach 产生候选和来源卡，选择规则已经明确时直接把队列交给 Media to Text，后者运行至约定产物。
