-- A shot owns the duration used by both image context and video generation.
-- Preserve historical millisecond values; new API input requires whole seconds.
ALTER TABLE shot_scripts
    DROP CHECK ck_shot_scripts_duration_ms,
    ADD CONSTRAINT ck_shot_scripts_duration_ms CHECK (duration_ms BETWEEN 1000 AND 3600000);
