-- Preserve all existing shots in episode 1 and all source records.
ALTER TABLE shot_scripts
    ADD COLUMN episode_number INT UNSIGNED NOT NULL DEFAULT 1 COMMENT 'Episode number' AFTER project_id,
    DROP INDEX uk_shots_creation_active_position,
    ADD UNIQUE KEY uk_shots_creation_active_position (project_id, episode_number, active_position),
    DROP INDEX idx_shots_creation_deleted_position,
    ADD INDEX idx_shots_creation_deleted_position (project_id, episode_number, deleted_at, position, id),
    ADD CONSTRAINT ck_shot_scripts_episode_number CHECK (episode_number BETWEEN 1 AND 1000);

ALTER TABLE script_shot_records
    MODIFY COLUMN script_id BIGINT UNSIGNED NULL COMMENT 'Source script, NULL for frozen local text';
