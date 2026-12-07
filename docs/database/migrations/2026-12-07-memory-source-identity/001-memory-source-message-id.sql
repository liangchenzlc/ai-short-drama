-- Run after 2026-12-01-home-composer/001-home-composer.sql.
ALTER TABLE `agent_memory_sources`
  ADD COLUMN `source_message_id` BIGINT UNSIGNED NULL AFTER `content_version`,
  ADD KEY `idx_agent_memory_sources_message` (`source_message_id`);

ALTER TABLE `agent_memory_forget_rules`
  DROP CHECK `ck_agent_memory_forget`,
  CHANGE COLUMN `source_fingerprints` `source_message_ids` JSON NOT NULL,
  ADD CONSTRAINT `ck_agent_memory_forget` CHECK (
    `forget_version` > 0 AND `active` IN (0, 1) AND JSON_TYPE(`source_message_ids`) = 'ARRAY'
  );
