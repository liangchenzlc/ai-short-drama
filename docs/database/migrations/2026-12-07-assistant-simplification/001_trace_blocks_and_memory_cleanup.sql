-- 2026-12-07: Assistant trace single source of truth & memory subsystem simplification
-- 1. Create dedicated agent_trace_blocks table (single source of truth for execution trace)
CREATE TABLE IF NOT EXISTS agent_trace_blocks (
    id BIGINT UNSIGNED NOT NULL,
    conversation_id BIGINT UNSIGNED NOT NULL,
    task_id BIGINT UNSIGNED NULL,
    run_id BIGINT UNSIGNED NOT NULL,
    scope_id BIGINT UNSIGNED NULL,
    parent_block_id BIGINT UNSIGNED NULL,
    operation_id BIGINT UNSIGNED NULL,
    tool_call_id BIGINT UNSIGNED NULL,
    kind VARCHAR(24) NOT NULL,
    status VARCHAR(24) NOT NULL,
    label VARCHAR(160) NOT NULL,
    item_seq BIGINT UNSIGNED NOT NULL,
    block_version BIGINT UNSIGNED NOT NULL DEFAULT 1,
    payload JSON NOT NULL,
    started_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT fk_agent_trace_blocks_conversation FOREIGN KEY (conversation_id) REFERENCES agent_conversations (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_agent_trace_blocks_run FOREIGN KEY (run_id, conversation_id) REFERENCES agent_runs (id, conversation_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT ck_agent_trace_blocks_kind CHECK (kind IN ('reasoning','tool','sandbox','subtask','wait','result')),
    CONSTRAINT ck_agent_trace_blocks_status CHECK (status IN ('running','waiting_input','waiting_media','succeeded','failed','cancelled','blocked')),
    CONSTRAINT ck_agent_trace_blocks_version CHECK (item_seq > 0 AND block_version > 0),
    CONSTRAINT ck_agent_trace_blocks_payload CHECK (JSON_TYPE(payload) = 'OBJECT')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci ROW_FORMAT=DYNAMIC;

CREATE INDEX idx_agent_trace_blocks_run ON agent_trace_blocks (run_id, item_seq, id);
CREATE INDEX idx_agent_trace_blocks_conv_seq ON agent_trace_blocks (conversation_id, item_seq, id);
CREATE INDEX idx_agent_trace_blocks_parent ON agent_trace_blocks (parent_block_id, item_seq, id);

-- 2. Remove conversation summary FK & columns from agent_conversations
ALTER TABLE agent_conversations
    DROP FOREIGN KEY fk_agent_conversations_summary,
    DROP COLUMN active_summary_id,
    DROP COLUMN summary_covers_until_seq,
    DROP COLUMN summary_generation;

-- 3. Drop the 5 retired memory subsystem tables (retaining agent_memory_items)
DROP TABLE IF EXISTS agent_memory_jobs;
DROP TABLE IF EXISTS agent_memory_forget_rules;
DROP TABLE IF EXISTS agent_memory_sources;
DROP TABLE IF EXISTS agent_memory_revisions;
DROP TABLE IF EXISTS agent_conversation_summaries;
