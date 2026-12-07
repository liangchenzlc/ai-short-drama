# 2026-12-07 · 长期记忆精确来源标识

`agent_memory_sources` 新增 `source_message_id` 记录记忆对应的真实消息 ID；`agent_memory_forget_rules` 将 `source_fingerprints` 替换为精确消息 ID 数组 `source_message_ids`，避免按内容哈希遗忘短消息（如“好的”“继续”）时误伤其他无关对话中的同文案消息。

- 已有库先核对 [上一阶段](../2026-12-01-home-composer/README.md)，备份后执行 [001-memory-source-message-id.sql](001-memory-source-message-id.sql)；新库用 [完整结构](../../schema/schema.mysql8.sql)。
- 迁移后旧的空或纯哈希规则不自动回填，后续遗忘操作将按精确 `source_message_id` 生效。
