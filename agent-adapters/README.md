# Subagent adapters

这些文件是可选增强，不是运行本 Skill 的必需条件。

互联网来源发现统一由 `agent-reach` 负责；本目录只提供媒体加工、交接审计与验收阶段的可选 subagent adapter。调用前仍须遵守当前环境的 subagent 授权规则。

## Claude Code

复制到项目级：

```bash
mkdir -p .claude/agents
cp agent-adapters/claude/.claude/agents/*.md .claude/agents/
```

或复制到用户级：

```bash
mkdir -p ~/.claude/agents
cp agent-adapters/claude/.claude/agents/*.md ~/.claude/agents/
```

Claude Code 会在会话启动时加载 `.claude/agents/` 或 `~/.claude/agents/` 里的 Markdown agent 文件。复制或修改后，重启 Claude Code 会话。

## Codex

复制到项目级：

```bash
mkdir -p .codex/agents
cp agent-adapters/codex/.codex/agents/*.toml .codex/agents/
```

或复制到用户级：

```bash
mkdir -p ~/.codex/agents
cp agent-adapters/codex/.codex/agents/*.toml ~/.codex/agents/
```

Codex 只在用户明确要求时 spawn subagents。调用前仍要确认 token 成本和任务范围。

## 推荐启用顺序

默认只需要：

- `source-auditor`
- `verifier`

高级场景再启用：

- `implementation-worker`
- `knowledge-indexer`
