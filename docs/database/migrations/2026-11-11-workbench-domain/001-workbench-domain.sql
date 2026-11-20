-- Execute only through backend/scripts/workbench_migration.py after its exact row cleanup.

-- Every dropped creation table must be proven empty; retained tables are never rebuilt.

-- The frozen legacy user_creation_drafts CHECK permits novel_adaptation; the target CREATE

-- below replaces it with the current purpose CHECK after the authorized drafts are cleared.

ALTER TABLE assets DROP FOREIGN KEY fk_assets_current_version;

DROP TABLE `sound_media_references`;

DROP TABLE `project_sounds`;

DROP TABLE `project_render_jobs`;

DROP TABLE `project_assembly_clips`;

DROP TABLE `image_operations`;

DROP TABLE `image_group_items`;

DROP TABLE `image_groups`;

DROP TABLE `shot_dialogues`;

DROP TABLE `character_voices`;

DROP TABLE `media_recycle_bin`;

DROP TABLE `shot_videos`;

DROP TABLE `shot_images`;

DROP TABLE `script_shot_records`;

DROP TABLE `shot_assets`;

DROP TABLE `asset_version_media_references`;

DROP TABLE `asset_versions`;

DROP TABLE `asset_image_candidates`;

DROP TABLE `project_script_revisions`;

DROP TABLE `agent_artifacts`;

DROP TABLE `project_voice_defaults`;

DROP TABLE `project_sound_modes`;

DROP TABLE `project_assemblies`;

DROP TABLE `user_creation_drafts`;

DROP TABLE `shot_scripts`;

DROP TABLE `assets`;

DROP TABLE `project_scripts`;

DROP TABLE `project_story_settings`;

ALTER TABLE projects DROP CHECK ck_projects_content_version, DROP CHECK ck_projects_storyboard_version, DROP COLUMN editing_script_id, DROP COLUMN content_version, DROP COLUMN storyboard_version, ADD COLUMN active_workspace_id BIGINT UNSIGNED NULL;

ALTER TABLE media_assets MODIFY COLUMN record_id BIGINT UNSIGNED NULL COMMENT '来源AI调用记录；手工上传为空';

CREATE TABLE `project_workspaces` (
  `id` BIGINT UNSIGNED NOT NULL,
  `project_id` BIGINT UNSIGNED NOT NULL,
  `sequence` INT UNSIGNED NOT NULL,
  `episodes_version` BIGINT UNSIGNED NOT NULL DEFAULT 1,
  `archived_at` DATETIME(6) NULL,
  `deleted_at` DATETIME(6) NULL,
  `creation_key` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NULL,
  `creation_hash` CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` BIGINT UNSIGNED NULL,
  `updated_by` BIGINT UNSIGNED NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT ck_workspaces_audit_time CHECK (updated_at >= created_at),
  CONSTRAINT ck_workspaces_creation_pair CHECK ((creation_key IS NULL AND creation_hash IS NULL) OR (creation_key IS NOT NULL AND CHAR_LENGTH(TRIM(creation_key)) > 0 AND creation_hash IS NOT NULL AND CHAR_LENGTH(creation_hash) = 64)),
  CONSTRAINT ck_workspaces_episodes_version CHECK (episodes_version > 0),
  CONSTRAINT ck_workspaces_sequence CHECK (sequence > 0),
  CONSTRAINT ck_workspaces_state CHECK (archived_at IS NULL OR deleted_at IS NULL),
  CONSTRAINT fk_workspaces_project FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_workspaces_id_project` (id, project_id),
  UNIQUE KEY `uk_workspaces_project_sequence` (project_id, sequence),
  UNIQUE KEY `uk_workspaces_creation_key` (`creation_key`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='一轮完整创作工作台；当前身份由项目指针决定' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `episodes` (
  `id` BIGINT UNSIGNED NOT NULL,
  `workspace_id` BIGINT UNSIGNED NOT NULL,
  `position` INT UNSIGNED NOT NULL,
  `title` VARCHAR(255) NOT NULL DEFAULT '',
  `outline` MEDIUMTEXT NOT NULL,
  `script` MEDIUMTEXT NOT NULL,
  `row_version` BIGINT UNSIGNED NOT NULL DEFAULT 1,
  `shots_version` BIGINT UNSIGNED NOT NULL DEFAULT 1,
  `deleted_at` DATETIME(6) NULL,
  `active_position` INT UNSIGNED GENERATED ALWAYS AS (CASE WHEN `deleted_at` IS NULL THEN `position` ELSE NULL END) STORED NULL,
  `creation_key` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NULL,
  `creation_hash` CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` BIGINT UNSIGNED NULL,
  `updated_by` BIGINT UNSIGNED NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT ck_episodes_audit_time CHECK (updated_at >= created_at),
  CONSTRAINT ck_episodes_creation_pair CHECK ((creation_key IS NULL AND creation_hash IS NULL) OR (creation_key IS NOT NULL AND CHAR_LENGTH(TRIM(creation_key)) > 0 AND creation_hash IS NOT NULL AND CHAR_LENGTH(creation_hash) = 64)),
  CONSTRAINT ck_episodes_position CHECK (position > 0),
  CONSTRAINT ck_episodes_versions CHECK (row_version > 0 AND shots_version > 0),
  CONSTRAINT fk_episodes_workspace FOREIGN KEY (workspace_id) REFERENCES project_workspaces (id) ON DELETE RESTRICT,
  UNIQUE KEY `uk_episodes_active_position` (workspace_id, active_position),
  UNIQUE KEY `uk_episodes_id_workspace` (id, workspace_id),
  KEY `idx_episodes_workspace_deleted_position` (`workspace_id`, `deleted_at`, `position`, `id`),
  UNIQUE KEY `uk_episodes_creation_key` (`creation_key`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `project_assemblies` (
  `id` BIGINT UNSIGNED NOT NULL,
  `project_id` BIGINT UNSIGNED NOT NULL,
  `workspace_id` BIGINT UNSIGNED NOT NULL,
  `aspect` VARCHAR(8) NOT NULL,
  `resolution` VARCHAR(16) NOT NULL DEFAULT '720p',
  `row_version` BIGINT UNSIGNED NOT NULL DEFAULT 1,
  `current_media_id` BIGINT UNSIGNED NULL,
  `last_edit_receipt` JSON NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT ck_assemblies_aspect CHECK (aspect IN ('auto','16:9','9:16')),
  CONSTRAINT ck_assemblies_resolution CHECK (resolution IN ('720p','1080p')),
  CONSTRAINT ck_assemblies_version CHECK (row_version > 0),
  CONSTRAINT fk_assemblies_media FOREIGN KEY (current_media_id) REFERENCES media_files (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_assemblies_workspace_project FOREIGN KEY (workspace_id, project_id) REFERENCES project_workspaces (id, project_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_assemblies_id_workspace` (id, workspace_id),
  UNIQUE KEY `uk_assemblies_workspace` (workspace_id)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='项目成片草稿与当前采用成片' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `project_sound_modes` (
  `workspace_id` BIGINT UNSIGNED NOT NULL,
  `project_id` BIGINT UNSIGNED NOT NULL,
  `row_version` BIGINT UNSIGNED NOT NULL,
  `mode` VARCHAR(16) NOT NULL,
  PRIMARY KEY (`workspace_id`),
  CONSTRAINT ck_project_sound_mode CHECK (mode IN ('legacy','native')),
  CONSTRAINT ck_project_sound_mode_version CHECK (row_version > 0),
  CONSTRAINT fk_projectsoundmode_workspace_project FOREIGN KEY (workspace_id, project_id) REFERENCES project_workspaces (id, project_id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `project_voice_defaults` (
  `workspace_id` BIGINT UNSIGNED NOT NULL,
  `project_id` BIGINT UNSIGNED NOT NULL,
  `row_version` BIGINT UNSIGNED NOT NULL,
  `voices` JSON NOT NULL,
  PRIMARY KEY (`workspace_id`),
  CONSTRAINT ck_voice_defaults_version CHECK (row_version > 0),
  CONSTRAINT ck_voice_defaults_voices CHECK (JSON_TYPE(voices) = 'OBJECT'),
  CONSTRAINT fk_voice_defaults_workspace_project FOREIGN KEY (workspace_id, project_id) REFERENCES project_workspaces (id, project_id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `story_documents` (
  `workspace_id` BIGINT UNSIGNED NOT NULL,
  `logline` TEXT NOT NULL,
  `synopsis` MEDIUMTEXT NOT NULL,
  `world_background` MEDIUMTEXT NOT NULL,
  `global_outline` MEDIUMTEXT NOT NULL,
  `row_version` BIGINT UNSIGNED NOT NULL DEFAULT 1,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` BIGINT UNSIGNED NULL,
  `updated_by` BIGINT UNSIGNED NULL,
  PRIMARY KEY (`workspace_id`),
  CONSTRAINT ck_story_documents_audit_time CHECK (updated_at >= created_at),
  CONSTRAINT ck_story_documents_version CHECK (row_version > 0),
  CONSTRAINT fk_story_document_workspace FOREIGN KEY (workspace_id) REFERENCES project_workspaces (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='工作台故事文档；梗概、世界背景与全局大纲独立于来源原文' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `subjects` (
  `id` BIGINT UNSIGNED NOT NULL,
  `workspace_id` BIGINT UNSIGNED NOT NULL,
  `kind` VARCHAR(16) COLLATE utf8mb4_bin NOT NULL,
  `name` VARCHAR(255) NOT NULL,
  `name_key` VARCHAR(255) COLLATE utf8mb4_0900_bin NOT NULL,
  `summary` TEXT NOT NULL,
  `description` MEDIUMTEXT NOT NULL,
  `profile` JSON NOT NULL DEFAULT (JSON_OBJECT()),
  `archived_at` DATETIME(6) NULL,
  `row_version` BIGINT UNSIGNED NOT NULL DEFAULT 1,
  `creation_key` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NULL,
  `creation_hash` CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` BIGINT UNSIGNED NULL,
  `updated_by` BIGINT UNSIGNED NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT ck_subjects_audit_time CHECK (updated_at >= created_at),
  CONSTRAINT ck_subjects_creation_pair CHECK ((creation_key IS NULL AND creation_hash IS NULL) OR (creation_key IS NOT NULL AND CHAR_LENGTH(TRIM(creation_key)) > 0 AND creation_hash IS NOT NULL AND CHAR_LENGTH(creation_hash) = 64)),
  CONSTRAINT ck_subjects_kind CHECK (kind IN ('character','scene','prop')),
  CONSTRAINT ck_subjects_name CHECK (CHAR_LENGTH(TRIM(name)) > 0),
  CONSTRAINT ck_subjects_name_key CHECK (CHAR_LENGTH(name_key) > 0),
  CONSTRAINT ck_subjects_profile CHECK (JSON_TYPE(profile) = 'OBJECT'),
  CONSTRAINT ck_subjects_version CHECK (row_version > 0),
  CONSTRAINT fk_subjects_workspace FOREIGN KEY (workspace_id) REFERENCES project_workspaces (id) ON DELETE RESTRICT,
  UNIQUE KEY `uk_subjects_id_workspace_kind` (id, workspace_id, kind),
  UNIQUE KEY `uk_subjects_workspace_kind_name` (workspace_id, kind, name_key),
  KEY `idx_subjects_workspace_kind_archived_id` (`workspace_id`, `kind`, `archived_at`, `id`),
  UNIQUE KEY `uk_subjects_creation_key` (`creation_key`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `user_creation_drafts` (
  `id` BIGINT UNSIGNED NOT NULL COMMENT 'Snowflake-generated stable identifier',
  `user_id` BIGINT UNSIGNED NOT NULL COMMENT '本人草稿所有者',
  `project_id` BIGINT UNSIGNED NOT NULL COMMENT 'Project scope',
  `workspace_id` BIGINT UNSIGNED NOT NULL,
  `object_id` BIGINT UNSIGNED NOT NULL COMMENT '素材或镜头的稳定对象ID',
  `purpose` VARCHAR(32) COLLATE utf8mb4_0900_bin NOT NULL COMMENT 'asset_image / storyboard_image / storyboard_video',
  `model_config_id` BIGINT UNSIGNED NULL COMMENT 'Saved model choice ID',
  `input_text` MEDIUMTEXT NOT NULL DEFAULT ('') COMMENT '本人本次输入；图片最多4000字符，视频最多16000字符',
  `image_settings` JSON NULL DEFAULT NULL COMMENT 'Image generation settings: aspect, resolution, count, layout',
  `video_settings` JSON NULL DEFAULT NULL COMMENT 'Video generation settings: aspect, resolution, duration_ms',
  `draft_version` BIGINT UNSIGNED NOT NULL DEFAULT 1 COMMENT 'Local draft version for UI conflict detection',
  `reference_media_ids` JSON NOT NULL DEFAULT (JSON_ARRAY()) COMMENT '个人参考图永久媒体ID；不保存展示URL',
  `video_references` JSON NOT NULL DEFAULT (JSON_ARRAY()) COMMENT '视频参考的素材或分镜图片身份',
  `source_version` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT 'Source object version when draft was last saved',
  `row_version` BIGINT UNSIGNED NOT NULL DEFAULT 1 COMMENT 'Optimistic concurrency token for server updates',
  `created_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT 'Creation timestamp',
  `updated_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT 'Last modification timestamp',
  PRIMARY KEY (`id`),
  CONSTRAINT ck_user_creation_drafts_draft_version CHECK (`draft_version` > 0),
  CONSTRAINT ck_user_creation_drafts_image_settings CHECK (`image_settings` IS NULL OR JSON_TYPE(`image_settings`) = 'OBJECT'),
  CONSTRAINT ck_user_creation_drafts_purpose CHECK (`purpose` IN ('asset_image', 'storyboard_image', 'storyboard_video')),
  CONSTRAINT ck_user_creation_drafts_reference_media_ids CHECK (JSON_TYPE(`reference_media_ids`) = 'ARRAY' AND JSON_LENGTH(`reference_media_ids`) <= 16),
  CONSTRAINT ck_user_creation_drafts_row_version CHECK (`row_version` > 0),
  CONSTRAINT ck_user_creation_drafts_video_references CHECK (JSON_TYPE(`video_references`) = 'ARRAY' AND JSON_LENGTH(`video_references`) <= 100),
  CONSTRAINT ck_user_creation_drafts_video_settings CHECK (`video_settings` IS NULL OR JSON_TYPE(`video_settings`) = 'OBJECT'),
  CONSTRAINT fk_user_creation_drafts_project_id FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_user_creation_drafts_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_user_creation_drafts_workspace_project FOREIGN KEY (workspace_id, project_id) REFERENCES project_workspaces (id, project_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_user_creation_drafts_scope` (user_id, workspace_id, object_id, purpose),
  KEY `idx_user_creation_drafts_user_project` (`user_id`, `project_id`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='本人、工作台、对象和用途独立的生成草稿' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `workspace_settings` (
  `workspace_id` BIGINT UNSIGNED NOT NULL,
  `origin` VARCHAR(16) COLLATE utf8mb4_bin NULL,
  `source_text` MEDIUMTEXT NOT NULL,
  `format` VARCHAR(16) COLLATE utf8mb4_bin NOT NULL DEFAULT 'single',
  `planned_episode_count` INT UNSIGNED NULL,
  `target_episode_duration_seconds` INT UNSIGNED NULL,
  `aspect_ratio` VARCHAR(5) COLLATE utf8mb4_bin NULL,
  `genre` VARCHAR(120) NOT NULL DEFAULT '',
  `visual_style` VARCHAR(120) NOT NULL DEFAULT '写实电影',
  `audience_gender` VARCHAR(16) COLLATE utf8mb4_bin NULL DEFAULT 'all',
  `audience_age` VARCHAR(16) COLLATE utf8mb4_bin NULL DEFAULT 'young',
  `row_version` BIGINT UNSIGNED NOT NULL DEFAULT 1,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` BIGINT UNSIGNED NULL,
  `updated_by` BIGINT UNSIGNED NULL,
  PRIMARY KEY (`workspace_id`),
  CONSTRAINT ck_settings_aspect_ratio CHECK (aspect_ratio IN ('9:16','16:9')),
  CONSTRAINT ck_settings_audience_age CHECK (audience_age IN ('all','young','middle','senior')),
  CONSTRAINT ck_settings_audience_gender CHECK (audience_gender IN ('all','female','male')),
  CONSTRAINT ck_settings_audit_time CHECK (updated_at >= created_at),
  CONSTRAINT ck_settings_duration CHECK (target_episode_duration_seconds BETWEEN 1 AND 3600),
  CONSTRAINT ck_settings_episode_count CHECK (planned_episode_count BETWEEN 1 AND 200),
  CONSTRAINT ck_settings_format CHECK (format IN ('single','series')),
  CONSTRAINT ck_settings_origin CHECK (origin IN ('idea','novel','outline','script')),
  CONSTRAINT ck_settings_version CHECK (row_version > 0),
  CONSTRAINT fk_settings_workspace FOREIGN KEY (workspace_id) REFERENCES project_workspaces (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='工作台作品设置与独立载入原文' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `assets` (
  `id` BIGINT UNSIGNED NOT NULL COMMENT '应用雪花算法生成；稳定且不可变的记录标识',
  `project_id` BIGINT UNSIGNED NOT NULL,
  `workspace_id` BIGINT UNSIGNED NOT NULL,
  `subject_id` BIGINT UNSIGNED NULL,
  `position` INT UNSIGNED NOT NULL,
  `deleted_at` DATETIME(6) NULL,
  `kind` VARCHAR(16) COLLATE utf8mb4_bin NOT NULL COMMENT '角色 / 场景 / 道具',
  `name` VARCHAR(255) NOT NULL COMMENT '素材名称，允许重名',
  `media_id` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '当前素材图片，尚未生成时可空',
  `row_version` BIGINT UNSIGNED NOT NULL DEFAULT 1 COMMENT '编辑并发版本',
  `current_version_id` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '角色当前不可变作品版本；非角色及未回填旧数据为空',
  `creation_key` VARCHAR(128) COLLATE utf8mb4_0900_bin NULL DEFAULT NULL,
  `creation_hash` CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL DEFAULT NULL,
  `created_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间；正常写入非空，历史未知可显式NULL',
  `updated_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '最近修改时间；正常写入非空，历史未知可显式NULL',
  `created_by` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '创建人；预留用户ID，暂不设外键',
  `updated_by` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '最近修改人；预留用户ID，暂不设外键',
  PRIMARY KEY (`id`),
  CONSTRAINT ck_assets_audit_time CHECK (`created_at` IS NULL OR `updated_at` IS NULL OR `updated_at` >= `created_at`),
  CONSTRAINT ck_assets_character_version CHECK (kind = 'character' OR current_version_id IS NULL),
  CONSTRAINT ck_assets_creation_pair CHECK ((`creation_key` IS NULL AND `creation_hash` IS NULL) OR (`creation_key` IS NOT NULL AND CHAR_LENGTH(TRIM(`creation_key`)) > 0 AND `creation_hash` IS NOT NULL AND CHAR_LENGTH(`creation_hash`) = 64)),
  CONSTRAINT ck_assets_kind CHECK (`kind` IN ('character', 'scene', 'prop')),
  CONSTRAINT ck_assets_name CHECK (CHAR_LENGTH(TRIM(`name`)) > 0),
  CONSTRAINT ck_assets_position CHECK (position > 0),
  CONSTRAINT ck_assets_row_version CHECK (`row_version` > 0),
  CONSTRAINT fk_assets_media_id FOREIGN KEY (media_id) REFERENCES media_files (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_assets_subject_workspace_kind FOREIGN KEY (subject_id, workspace_id, kind) REFERENCES subjects (id, workspace_id, kind) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_assets_workspace_project FOREIGN KEY (workspace_id, project_id) REFERENCES project_workspaces (id, project_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_assets_id_workspace` (id, workspace_id),
  KEY `idx_assets_current_version` (`id`, `current_version_id`),
  KEY `idx_assets_kind_name` (`kind`, `name`),
  KEY `idx_assets_media_id` (`media_id`),
  KEY `idx_assets_workspace_order` (`workspace_id`, `deleted_at`, `position`, `id`),
  UNIQUE KEY `uk_assets_creation_key` (`creation_key`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='素材' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `episode_script_revisions` (
  `id` BIGINT UNSIGNED NOT NULL,
  `episode_id` BIGINT UNSIGNED NOT NULL,
  `before_version` BIGINT UNSIGNED NOT NULL,
  `after_version` BIGINT UNSIGNED NOT NULL,
  `source` VARCHAR(24) NOT NULL,
  `before_content` MEDIUMTEXT NOT NULL,
  `after_content` MEDIUMTEXT NOT NULL,
  `created_by` BIGINT UNSIGNED NULL,
  `created_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT ck_episode_revisions_version CHECK (after_version > before_version),
  CONSTRAINT fk_episode_revisions_episode FOREIGN KEY (episode_id) REFERENCES episodes (id) ON DELETE RESTRICT,
  UNIQUE KEY `uk_episode_revisions_version` (episode_id, after_version)
) ENGINE=InnoDB CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `project_render_jobs` (
  `initiated_by` BIGINT UNSIGNED NULL,
  `id` BIGINT UNSIGNED NOT NULL,
  `assembly_id` BIGINT UNSIGNED NOT NULL,
  `kind` VARCHAR(16) NOT NULL,
  `status` VARCHAR(16) NOT NULL DEFAULT 'queued',
  `stage` VARCHAR(24) NOT NULL DEFAULT 'queued',
  `snapshot` JSON NOT NULL,
  `context_hash` CHAR(64) CHARACTER SET ascii NOT NULL,
  `idempotency_key` VARCHAR(128) COLLATE utf8mb4_0900_bin NOT NULL,
  `request_hash` CHAR(64) CHARACTER SET ascii NOT NULL,
  `progress` INT UNSIGNED NOT NULL DEFAULT 0,
  `attempts` INT UNSIGNED NOT NULL DEFAULT 0,
  `message_version` BIGINT UNSIGNED NOT NULL DEFAULT 1,
  `next_run_at` DATETIME(6) NOT NULL,
  `lease_token` CHAR(32) CHARACTER SET ascii NULL,
  `locked_until` DATETIME(6) NULL,
  `cancel_requested` INT UNSIGNED NOT NULL DEFAULT 0,
  `output_media_id` BIGINT UNSIGNED NULL,
  `manifest` JSON NULL,
  `error` JSON NULL,
  `retry_of_id` BIGINT UNSIGNED NULL COMMENT '原任务ID，由服务层验证同成片归属',
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `finished_at` DATETIME(6) NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT ck_render_jobs_error CHECK (error IS NULL OR JSON_TYPE(error) = 'OBJECT'),
  CONSTRAINT ck_render_jobs_kind CHECK (kind IN ('probe','export','preview','transcription','audio_analysis')),
  CONSTRAINT ck_render_jobs_manifest CHECK (manifest IS NULL OR JSON_TYPE(manifest) = 'OBJECT'),
  CONSTRAINT ck_render_jobs_progress CHECK (progress <= 100 AND cancel_requested IN (0,1)),
  CONSTRAINT ck_render_jobs_snapshot CHECK (JSON_TYPE(snapshot) = 'OBJECT'),
  CONSTRAINT ck_render_jobs_status CHECK (status IN ('queued','running','succeeded','failed','cancelled')),
  CONSTRAINT ck_render_jobs_version CHECK (message_version > 0),
  CONSTRAINT fk_project_render_jobs_initiated_by FOREIGN KEY (initiated_by) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_render_jobs_assembly FOREIGN KEY (assembly_id) REFERENCES project_assemblies (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_render_jobs_media FOREIGN KEY (output_media_id) REFERENCES media_files (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_render_jobs_request` (assembly_id, kind, idempotency_key),
  KEY `idx_render_jobs_history` (`assembly_id`, `kind`, `created_at`, `id`),
  KEY `idx_render_jobs_schedule` (`status`, `next_run_at`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='本地媒体探测与成片合成任务，不调用AI供应商' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `project_sounds` (
  `assembly_id` BIGINT UNSIGNED NOT NULL,
  `row_version` BIGINT UNSIGNED NOT NULL,
  `document` JSON NOT NULL,
  `reviewed_timeline_hash` CHAR(64) CHARACTER SET ascii NULL,
  `last_receipt` JSON NULL,
  `updated_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`assembly_id`),
  CONSTRAINT ck_sounds_document CHECK (JSON_TYPE(document) = 'OBJECT'),
  CONSTRAINT ck_sounds_version CHECK (row_version > 0),
  CONSTRAINT fk_sounds_assembly FOREIGN KEY (assembly_id) REFERENCES project_assemblies (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `shot_scripts` (
  `id` BIGINT UNSIGNED NOT NULL COMMENT '应用雪花算法生成；稳定且不可变的记录标识',
  `project_id` BIGINT UNSIGNED NOT NULL COMMENT '所属项目',
  `workspace_id` BIGINT UNSIGNED NOT NULL COMMENT '所属工作台',
  `episode_id` BIGINT UNSIGNED NOT NULL COMMENT '所属实际分集',
  `position` INT UNSIGNED NOT NULL COMMENT '本集镜头顺序',
  `script` MEDIUMTEXT NOT NULL DEFAULT ('') COMMENT '分镜脚本正文',
  `details` JSON NOT NULL DEFAULT (JSON_OBJECT()) COMMENT '镜头创作资料',
  `duration_ms` INT UNSIGNED NOT NULL DEFAULT 3000 COMMENT '建议镜头时长（毫秒）',
  `source_excerpt` MEDIUMTEXT NOT NULL DEFAULT ('') COMMENT '生成分镜的连续剧本原文依据',
  `row_version` BIGINT UNSIGNED NOT NULL DEFAULT 1 COMMENT '单镜头并发版本',
  `title` VARCHAR(255) NOT NULL DEFAULT '' COMMENT '镜头名称；旧记录为空',
  `shot_size` VARCHAR(20) NULL DEFAULT NULL COMMENT '受限景别元信息',
  `deleted_at` DATETIME(6) NULL DEFAULT NULL COMMENT '归档时间',
  `active_position` INT UNSIGNED GENERATED ALWAYS AS (CASE WHEN `deleted_at` IS NULL THEN `position` ELSE NULL END) STORED NULL,
  `creation_key` VARCHAR(128) COLLATE utf8mb4_0900_bin NULL DEFAULT NULL,
  `creation_hash` CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL DEFAULT NULL,
  `created_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间；正常写入非空，历史未知可显式NULL',
  `updated_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '最近修改时间；正常写入非空，历史未知可显式NULL',
  `created_by` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '创建人；预留用户ID，暂不设外键',
  `updated_by` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '最近修改人；预留用户ID，暂不设外键',
  PRIMARY KEY (`id`),
  CONSTRAINT ck_shot_scripts_audit_time CHECK (`created_at` IS NULL OR `updated_at` IS NULL OR `updated_at` >= `created_at`),
  CONSTRAINT ck_shot_scripts_creation CHECK ((`creation_key` IS NULL AND `creation_hash` IS NULL) OR (`creation_key` IS NOT NULL AND CHAR_LENGTH(TRIM(`creation_key`)) > 0 AND `creation_hash` IS NOT NULL AND CHAR_LENGTH(`creation_hash`) = 64)),
  CONSTRAINT ck_shot_scripts_deleted_time CHECK (`deleted_at` IS NULL OR `created_at` IS NULL OR `deleted_at` >= `created_at`),
  CONSTRAINT ck_shot_scripts_duration_ms CHECK (`duration_ms` BETWEEN 1000 AND 3600000),
  CONSTRAINT ck_shot_scripts_position CHECK (`position` > 0),
  CONSTRAINT ck_shot_scripts_row_version CHECK (`row_version` > 0),
  CONSTRAINT ck_shot_scripts_shot_size CHECK (`shot_size` IS NULL OR `shot_size` IN ('full_shot','medium_shot','close_up','extreme_close_up','wide_shot','two_shot')),
  CONSTRAINT fk_shot_scripts_episode_workspace FOREIGN KEY (episode_id, workspace_id) REFERENCES episodes (id, workspace_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_shot_scripts_workspace_project FOREIGN KEY (workspace_id, project_id) REFERENCES project_workspaces (id, project_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_shots_creation_active_position` (episode_id, active_position),
  UNIQUE KEY `uk_shots_creation_key` (creation_key),
  UNIQUE KEY `uk_shots_id_creation` (id, project_id),
  UNIQUE KEY `uk_shots_id_workspace` (id, workspace_id),
  KEY `idx_shots_episode_deleted_position` (`episode_id`, `deleted_at`, `position`, `id`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='分镜脚本' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `sound_media_references` (
  `assembly_id` BIGINT UNSIGNED NOT NULL,
  `media_id` BIGINT UNSIGNED NOT NULL,
  `proxy_media_id` BIGINT UNSIGNED NULL,
  PRIMARY KEY (`assembly_id`, `media_id`),
  CONSTRAINT fk_sound_refs_assembly FOREIGN KEY (assembly_id) REFERENCES project_assemblies (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_sound_refs_media FOREIGN KEY (media_id) REFERENCES media_files (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_sound_refs_proxy FOREIGN KEY (proxy_media_id) REFERENCES media_files (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `asset_versions` (
  `id` BIGINT UNSIGNED NOT NULL,
  `asset_id` BIGINT UNSIGNED NOT NULL,
  `version` BIGINT UNSIGNED NOT NULL,
  `source_row_version` BIGINT UNSIGNED NOT NULL,
  `snapshot_json` JSON NOT NULL,
  `content_hash` CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `created_by` BIGINT UNSIGNED NULL DEFAULT NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT ck_asset_versions_hash CHECK (CHAR_LENGTH(content_hash) = 64),
  CONSTRAINT ck_asset_versions_snapshot CHECK (JSON_TYPE(snapshot_json) = 'OBJECT'),
  CONSTRAINT ck_asset_versions_source_version CHECK (source_row_version > 0),
  CONSTRAINT ck_asset_versions_version CHECK (version > 0),
  CONSTRAINT fk_asset_versions_asset FOREIGN KEY (asset_id) REFERENCES assets (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_asset_versions_owner_id` (asset_id, id),
  UNIQUE KEY `uk_asset_versions_version` (asset_id, version)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='角色不可变作品版本；审计不编造旧历史' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `character_voices` (
  `project_id` BIGINT UNSIGNED NOT NULL,
  `asset_id` BIGINT UNSIGNED NOT NULL,
  `row_version` BIGINT UNSIGNED NOT NULL,
  `record_id` BIGINT UNSIGNED NULL,
  `media_id` BIGINT UNSIGNED NULL,
  PRIMARY KEY (`project_id`, `asset_id`),
  CONSTRAINT ck_character_voice_binding_pair CHECK ((record_id IS NULL AND media_id IS NULL) OR (record_id IS NOT NULL AND media_id IS NOT NULL)),
  CONSTRAINT ck_character_voice_version CHECK (row_version > 0),
  CONSTRAINT fk_charactervoice_asset_id FOREIGN KEY (asset_id) REFERENCES assets (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_charactervoice_media_id FOREIGN KEY (media_id) REFERENCES media_files (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_charactervoice_project_id FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_charactervoice_record_id FOREIGN KEY (record_id) REFERENCES ai_generation_records (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `image_groups` (
  `id` BIGINT UNSIGNED NOT NULL,
  `asset_id` BIGINT UNSIGNED NULL,
  `shot_id` BIGINT UNSIGNED NULL,
  `active_slot` INT UNSIGNED NULL,
  `kind` VARCHAR(24) NOT NULL,
  `status` VARCHAR(24) NOT NULL,
  `expected_count` INT UNSIGNED NOT NULL,
  `task_id` BIGINT UNSIGNED NULL,
  `primary_index` INT UNSIGNED NULL,
  `primary_mode` VARCHAR(16) NOT NULL,
  `primary_version` BIGINT UNSIGNED NOT NULL,
  `source_context` JSON NOT NULL,
  `notice` VARCHAR(255) NULL,
  `created_by` BIGINT UNSIGNED NULL,
  `created_at` DATETIME(6) NOT NULL,
  `scope_user_id` BIGINT UNSIGNED NULL,
  `project_id` BIGINT UNSIGNED NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT ck_image_groups_active CHECK (active_slot IS NULL OR active_slot = 1),
  CONSTRAINT ck_image_groups_count CHECK (expected_count BETWEEN 1 AND 25),
  CONSTRAINT ck_image_groups_target CHECK ((asset_id IS NULL) <> (shot_id IS NULL)),
  CONSTRAINT fk_image_groups_asset_id FOREIGN KEY (asset_id) REFERENCES assets (id),
  CONSTRAINT fk_image_groups_project_id FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_image_groups_scope_user_id FOREIGN KEY (scope_user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_image_groups_shot_id FOREIGN KEY (shot_id) REFERENCES shot_scripts (id),
  CONSTRAINT fk_image_groups_task_id FOREIGN KEY (task_id) REFERENCES async_tasks (id),
  UNIQUE KEY `uk_image_groups_asset_current` (asset_id, active_slot),
  UNIQUE KEY `uk_image_groups_shot_current` (shot_id, active_slot),
  UNIQUE KEY `uk_image_groups_task` (task_id),
  KEY `idx_image_groups_scope` (`project_id`, `scope_user_id`, `created_at`)
) ENGINE=InnoDB CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `project_assembly_clips` (
  `id` BIGINT UNSIGNED NOT NULL,
  `assembly_id` BIGINT UNSIGNED NOT NULL,
  `workspace_id` BIGINT UNSIGNED NOT NULL,
  `shot_id` BIGINT UNSIGNED NULL,
  `source_type` VARCHAR(8) NOT NULL DEFAULT 'shot',
  `display_duration_ms` BIGINT UNSIGNED NULL,
  `transform` JSON NULL,
  `media_id` BIGINT UNSIGNED NULL,
  `position` INT UNSIGNED NOT NULL,
  `included` INT UNSIGNED NOT NULL DEFAULT 1,
  `muted` INT UNSIGNED NOT NULL DEFAULT 0,
  `trim_in_ms` BIGINT UNSIGNED NOT NULL DEFAULT 0,
  `trim_out_ms` BIGINT UNSIGNED NULL,
  `client_key` CHAR(36) CHARACTER SET ascii NULL,
  `removed` INT UNSIGNED NOT NULL DEFAULT 0,
  `source_context_hash` CHAR(64) CHARACTER SET ascii NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT ck_assembly_clips_flags CHECK (included IN (0,1) AND muted IN (0,1)),
  CONSTRAINT ck_assembly_clips_position CHECK (position > 0),
  CONSTRAINT ck_assembly_clips_removed CHECK (removed IN (0,1)),
  CONSTRAINT ck_assembly_clips_source CHECK (source_type IN ('shot','video','image')),
  CONSTRAINT ck_assembly_clips_transform CHECK (transform IS NULL OR JSON_TYPE(transform) = 'OBJECT'),
  CONSTRAINT ck_assembly_clips_trim CHECK (trim_out_ms IS NULL OR trim_out_ms > trim_in_ms),
  CONSTRAINT fk_assembly_clips_assembly_workspace FOREIGN KEY (assembly_id, workspace_id) REFERENCES project_assemblies (id, workspace_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_assembly_clips_media FOREIGN KEY (media_id) REFERENCES media_files (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_assembly_clips_shot_workspace FOREIGN KEY (shot_id, workspace_id) REFERENCES shot_scripts (id, workspace_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_assembly_clips_client` (assembly_id, client_key),
  UNIQUE KEY `uk_assembly_clips_position` (assembly_id, position),
  KEY `idx_assembly_clips_shot` (`assembly_id`, `shot_id`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='成片片段顺序与非破坏性剪辑设置' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `script_shot_records` (
  `id` BIGINT UNSIGNED NOT NULL COMMENT '应用雪花算法生成；稳定且不可变的记录标识',
  `workspace_id` BIGINT UNSIGNED NOT NULL,
  `episode_id` BIGINT UNSIGNED NOT NULL,
  `source_row_version` BIGINT UNSIGNED NOT NULL COMMENT '受理时的分集正文版本',
  `shot_id` BIGINT UNSIGNED NOT NULL COMMENT '生成得到的分镜',
  `batch_id` BIGINT UNSIGNED NOT NULL COMMENT '一次生成的批次标识；不是外键',
  `model_id` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '本次使用的文本模型配置；演示数据可空',
  `created_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间；正常写入非空，历史未知可显式NULL',
  `created_by` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '创建人；预留用户ID，暂不设外键',
  PRIMARY KEY (`id`),
  CONSTRAINT ck_script_shot_records_batch CHECK (`batch_id` > 0),
  CONSTRAINT ck_script_shot_records_source_version CHECK (source_row_version > 0),
  CONSTRAINT fk_script_shot_records_episode_workspace FOREIGN KEY (episode_id, workspace_id) REFERENCES episodes (id, workspace_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_script_shot_records_model_id FOREIGN KEY (model_id) REFERENCES ai_model_configs (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_script_shot_records_shot_workspace FOREIGN KEY (shot_id, workspace_id) REFERENCES shot_scripts (id, workspace_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_script_shot_batch_shot` (batch_id, shot_id),
  KEY `idx_script_shot_records_model_id` (`model_id`),
  KEY `idx_script_shot_records_shot_id` (`shot_id`),
  KEY `idx_script_shot_source` (`episode_id`, `batch_id`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='剧本生成分镜脚本记录' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `shot_assets` (
  `id` BIGINT UNSIGNED NOT NULL COMMENT '应用雪花算法生成；稳定且不可变的记录标识',
  `project_id` BIGINT UNSIGNED NOT NULL COMMENT '必须等于镜头所属项目',
  `workspace_id` BIGINT UNSIGNED NOT NULL COMMENT '镜头与资产共同所属工作台',
  `asset_id` BIGINT UNSIGNED NOT NULL COMMENT '镜头引用的素材',
  `shot_id` BIGINT UNSIGNED NOT NULL COMMENT '所属镜头',
  `created_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间；正常写入非空，历史未知可显式NULL',
  `updated_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '最近修改时间；正常写入非空，历史未知可显式NULL',
  `created_by` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '创建人；预留用户ID，暂不设外键',
  `updated_by` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '最近修改人；预留用户ID，暂不设外键',
  PRIMARY KEY (`id`),
  CONSTRAINT ck_shot_assets_audit_time CHECK (`created_at` IS NULL OR `updated_at` IS NULL OR `updated_at` >= `created_at`),
  CONSTRAINT fk_shot_assets_asset_workspace FOREIGN KEY (asset_id, workspace_id) REFERENCES assets (id, workspace_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_shot_assets_shot_creation FOREIGN KEY (shot_id, project_id) REFERENCES shot_scripts (id, project_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_shot_assets_shot_workspace FOREIGN KEY (shot_id, workspace_id) REFERENCES shot_scripts (id, workspace_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_shot_assets_asset` (shot_id, asset_id),
  KEY `idx_shot_assets_asset_id` (`asset_id`),
  KEY `idx_shot_assets_creation` (`project_id`, `shot_id`),
  KEY `idx_shot_assets_shot_id_project_id` (`shot_id`, `project_id`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='分镜素材关联' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `shot_dialogues` (
  `shot_id` BIGINT UNSIGNED NOT NULL,
  `row_version` BIGINT UNSIGNED NOT NULL,
  `document` JSON NOT NULL,
  `receipt` JSON NULL,
  PRIMARY KEY (`shot_id`),
  CONSTRAINT ck_shot_dialogue_document CHECK (JSON_TYPE(document) = 'OBJECT'),
  CONSTRAINT ck_shot_dialogue_version CHECK (row_version > 0),
  CONSTRAINT fk_shotdialogue_shot_id FOREIGN KEY (shot_id) REFERENCES shot_scripts (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `shot_images` (
  `id` BIGINT UNSIGNED NOT NULL COMMENT '应用雪花算法生成；稳定且不可变的记录标识',
  `project_id` BIGINT UNSIGNED NOT NULL COMMENT '所属项目，与镜头一致',
  `shot_id` BIGINT UNSIGNED NOT NULL COMMENT '所属镜头',
  `layout` VARCHAR(16) COLLATE utf8mb4_0900_bin NULL COMMENT '单图 / 四格 / 五格 / 九格',
  `aspect` VARCHAR(8) COLLATE utf8mb4_0900_bin NULL COMMENT '具体画幅：16:9、9:16、1:1、4:3或3:4',
  `resolution` VARCHAR(32) COLLATE utf8mb4_0900_bin NULL COMMENT '请求清晰度，如1K、2K、4K',
  `prompt` MEDIUMTEXT NULL COMMENT '本次生图提示词；手工上传为空',
  `media_id` BIGINT UNSIGNED NOT NULL COMMENT '用户确认采用的图片，不能为空',
  `model_id` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '生图配置；手动导入时可空',
  `context_hash` CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL DEFAULT NULL COMMENT '采用时的shot-context-v1摘要',
  `created_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间；正常写入非空，历史未知可显式NULL',
  `updated_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '最近修改时间；正常写入非空，历史未知可显式NULL',
  `created_by` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '创建人；预留用户ID，暂不设外键',
  `updated_by` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '最近修改人；预留用户ID，暂不设外键',
  PRIMARY KEY (`id`),
  CONSTRAINT ck_shot_images_aspect CHECK (`aspect` IN ('16:9', '9:16', '1:1', '4:3', '3:4')),
  CONSTRAINT ck_shot_images_audit_time CHECK (`created_at` IS NULL OR `updated_at` IS NULL OR `updated_at` >= `created_at`),
  CONSTRAINT ck_shot_images_context_hash CHECK (`context_hash` IS NULL OR CHAR_LENGTH(`context_hash`) = 64),
  CONSTRAINT ck_shot_images_layout CHECK (`layout` IS NULL OR `layout` IN ('single', 'four', 'five', 'nine')),
  CONSTRAINT ck_shot_images_resolution CHECK (`resolution` IS NULL OR CHAR_LENGTH(TRIM(`resolution`)) > 0),
  CONSTRAINT fk_shot_images_media_id FOREIGN KEY (media_id) REFERENCES media_files (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_shot_images_model_id FOREIGN KEY (model_id) REFERENCES ai_model_configs (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_shot_images_shot_creation FOREIGN KEY (shot_id, project_id) REFERENCES shot_scripts (id, project_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_shot_images_shot` (shot_id),
  KEY `idx_shot_images_creation` (`project_id`, `shot_id`),
  KEY `idx_shot_images_media_id` (`media_id`),
  KEY `idx_shot_images_model_id` (`model_id`),
  KEY `idx_shot_images_shot_id_project_id` (`shot_id`, `project_id`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='分镜图' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `shot_videos` (
  `id` BIGINT UNSIGNED NOT NULL COMMENT '应用雪花算法生成；稳定且不可变的记录标识',
  `project_id` BIGINT UNSIGNED NOT NULL COMMENT '所属项目，与镜头一致',
  `shot_id` BIGINT UNSIGNED NOT NULL COMMENT '所属镜头',
  `media_id` BIGINT UNSIGNED NOT NULL COMMENT '视频历史文件，包含上传与生成结果',
  `active_slot` TINYINT UNSIGNED NULL DEFAULT NULL COMMENT '1为当前视频，NULL为可重新选用的历史',
  `created_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '创建时间；正常写入非空，历史未知可显式NULL',
  `updated_at` DATETIME(6) NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '最近修改时间；正常写入非空，历史未知可显式NULL',
  `created_by` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '创建人；预留用户ID，暂不设外键',
  `updated_by` BIGINT UNSIGNED NULL DEFAULT NULL COMMENT '最近修改人；预留用户ID，暂不设外键',
  PRIMARY KEY (`id`),
  CONSTRAINT ck_shot_videos_active CHECK (`active_slot` IS NULL OR `active_slot` = 1),
  CONSTRAINT ck_shot_videos_audit_time CHECK (`created_at` IS NULL OR `updated_at` IS NULL OR `updated_at` >= `created_at`),
  CONSTRAINT fk_shot_videos_media_id FOREIGN KEY (media_id) REFERENCES media_files (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_shot_videos_shot_creation FOREIGN KEY (shot_id, project_id) REFERENCES shot_scripts (id, project_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_shot_videos_active` (shot_id, active_slot),
  UNIQUE KEY `uk_shot_videos_media` (shot_id, media_id),
  KEY `idx_shot_videos_creation` (`project_id`, `shot_id`),
  KEY `idx_shot_videos_media_id` (`media_id`),
  KEY `idx_shot_videos_shot_id_project_id` (`shot_id`, `project_id`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='分镜视频' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `asset_version_media_references` (
  `id` BIGINT UNSIGNED NOT NULL,
  `asset_id` BIGINT UNSIGNED NOT NULL,
  `version_id` BIGINT UNSIGNED NOT NULL,
  `purpose` VARCHAR(24) COLLATE utf8mb4_0900_bin NOT NULL,
  `role` VARCHAR(32) COLLATE utf8mb4_0900_bin NOT NULL DEFAULT '',
  `ordinal` INT UNSIGNED NOT NULL,
  `media_id` BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT ck_asset_version_media_ordinal CHECK (ordinal >= 0),
  CONSTRAINT ck_asset_version_media_purpose_role CHECK ((purpose = 'representation' AND `role` IN ('primary','front','side','back','turnaround_sheet','expression_sheet')) OR (purpose = 'generation_reference' AND `role` = '')),
  CONSTRAINT fk_asset_version_media_file FOREIGN KEY (media_id) REFERENCES media_files (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_asset_version_media_version FOREIGN KEY (asset_id, version_id) REFERENCES asset_versions (asset_id, id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_asset_version_media_slot` (asset_id, version_id, purpose, ordinal),
  KEY `idx_asset_version_media_file` (`media_id`)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC CHARSET=utf8mb4 COMMENT='角色版本表示图及生成参考；真实媒体外键保护历史' COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `image_group_items` (
  `id` BIGINT UNSIGNED NOT NULL,
  `group_id` BIGINT UNSIGNED NOT NULL,
  `output_index` INT UNSIGNED NOT NULL,
  `media_id` BIGINT UNSIGNED NULL,
  `item_version` BIGINT UNSIGNED NOT NULL,
  `origin` JSON NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT ck_image_group_items_position CHECK (output_index BETWEEN 1 AND 25),
  CONSTRAINT ck_image_group_items_version CHECK (item_version > 0),
  CONSTRAINT fk_image_group_items_group_id FOREIGN KEY (group_id) REFERENCES image_groups (id),
  CONSTRAINT fk_image_group_items_media_id FOREIGN KEY (media_id) REFERENCES media_files (id),
  UNIQUE KEY `uk_image_group_items_position` (group_id, output_index)
) ENGINE=InnoDB CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `image_operations` (
  `id` BIGINT UNSIGNED NOT NULL,
  `item_id` BIGINT UNSIGNED NOT NULL,
  `source_media_id` BIGINT UNSIGNED NOT NULL,
  `source_version` BIGINT UNSIGNED NOT NULL,
  `operation_type` VARCHAR(24) NOT NULL,
  `parameters` JSON NOT NULL,
  `prepared_data` JSON NOT NULL,
  `upload_checksum` VARCHAR(64) NULL,
  `mask_media_id` BIGINT UNSIGNED NULL,
  `result_media_id` BIGINT UNSIGNED NULL,
  `result_group_id` BIGINT UNSIGNED NULL,
  `task_id` BIGINT UNSIGNED NULL,
  `request_key` VARCHAR(128) COLLATE utf8mb4_0900_bin NOT NULL,
  `request_hash` VARCHAR(64) NOT NULL,
  `status` VARCHAR(24) NOT NULL,
  `created_by` BIGINT UNSIGNED NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `scope_user_id` BIGINT UNSIGNED NULL,
  `project_id` BIGINT UNSIGNED NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT fk_image_operations_created_by FOREIGN KEY (created_by) REFERENCES users (id),
  CONSTRAINT fk_image_operations_item_id FOREIGN KEY (item_id) REFERENCES image_group_items (id),
  CONSTRAINT fk_image_operations_mask_media_id FOREIGN KEY (mask_media_id) REFERENCES media_files (id),
  CONSTRAINT fk_image_operations_project_id FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_image_operations_result_group_id FOREIGN KEY (result_group_id) REFERENCES image_groups (id),
  CONSTRAINT fk_image_operations_result_media_id FOREIGN KEY (result_media_id) REFERENCES media_files (id),
  CONSTRAINT fk_image_operations_scope_user_id FOREIGN KEY (scope_user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_image_operations_source_media_id FOREIGN KEY (source_media_id) REFERENCES media_files (id),
  CONSTRAINT fk_image_operations_task_id FOREIGN KEY (task_id) REFERENCES async_tasks (id),
  UNIQUE KEY `uk_image_operations_request` (created_by, request_key),
  KEY `idx_image_operations_item` (`item_id`, `created_at`)
) ENGINE=InnoDB CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE `agent_artifacts` (
  `id` BIGINT UNSIGNED NOT NULL,
  `project_id` BIGINT UNSIGNED NOT NULL,
  `workspace_id` BIGINT UNSIGNED NULL,
  `episode_id` BIGINT UNSIGNED NULL,
  `tool_call_id` BIGINT UNSIGNED NOT NULL,
  `result_index` INT UNSIGNED NOT NULL,
  `kind` VARCHAR(32) COLLATE utf8mb4_0900_bin NOT NULL,
  `status` VARCHAR(16) COLLATE utf8mb4_0900_bin NOT NULL DEFAULT 'ready',
  `row_version` BIGINT UNSIGNED NOT NULL DEFAULT 1,
  `source_snapshot` JSON NOT NULL DEFAULT (JSON_OBJECT()),
  `source_content` MEDIUMTEXT NULL,
  `metadata_json` JSON NOT NULL DEFAULT (JSON_OBJECT()),
  `proposed_patch` JSON NULL,
  `generation_task_id` BIGINT UNSIGNED NULL,
  `media_asset_id` BIGINT UNSIGNED NULL,
  `media_id` BIGINT UNSIGNED NULL,
  `target_asset_id` BIGINT UNSIGNED NULL,
  `target_shot_id` BIGINT UNSIGNED NULL,
  `created_by` BIGINT UNSIGNED NOT NULL,
  `applied_by` BIGINT UNSIGNED NULL,
  `applied_at` DATETIME(6) NULL,
  `apply_receipt` JSON NULL,
  `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`id`),
  CONSTRAINT ck_agent_artifacts_adoption CHECK ((status = 'applied' AND applied_by IS NOT NULL AND applied_at IS NOT NULL AND apply_receipt IS NOT NULL) OR (status <> 'applied' AND applied_by IS NULL AND applied_at IS NULL AND apply_receipt IS NULL)),
  CONSTRAINT ck_agent_artifacts_asset_patch CHECK (kind <> 'asset_patch' OR (target_asset_id IS NOT NULL AND proposed_patch IS NOT NULL)),
  CONSTRAINT ck_agent_artifacts_asset_scope CHECK (target_asset_id IS NULL OR episode_id IS NULL),
  CONSTRAINT ck_agent_artifacts_episode_kind CHECK ((kind NOT IN ('script_candidate','storyboard_candidate','shot_patch') AND target_shot_id IS NULL) OR episode_id IS NOT NULL),
  CONSTRAINT ck_agent_artifacts_episode_workspace CHECK (episode_id IS NULL OR workspace_id IS NOT NULL),
  CONSTRAINT ck_agent_artifacts_kind CHECK (kind IN ('novel_proposal','text_proposal','script_candidate','asset_patch','shot_patch','extraction_candidate','storyboard_candidate','image_candidate','video_candidate')),
  CONSTRAINT ck_agent_artifacts_numbers CHECK (row_version > 0 AND result_index > 0),
  CONSTRAINT ck_agent_artifacts_objects CHECK (JSON_TYPE(source_snapshot) = 'OBJECT' AND JSON_TYPE(metadata_json) = 'OBJECT' AND (proposed_patch IS NULL OR JSON_TYPE(proposed_patch) = 'OBJECT') AND (apply_receipt IS NULL OR JSON_TYPE(apply_receipt) = 'OBJECT')),
  CONSTRAINT ck_agent_artifacts_script_candidate CHECK (kind <> 'script_candidate' OR (source_content IS NOT NULL AND CHAR_LENGTH(TRIM(source_content)) > 0)),
  CONSTRAINT ck_agent_artifacts_shot_patch CHECK (kind <> 'shot_patch' OR (target_shot_id IS NOT NULL AND proposed_patch IS NOT NULL)),
  CONSTRAINT ck_agent_artifacts_source_size CHECK (source_content IS NULL OR OCTET_LENGTH(source_content) <= 1048576),
  CONSTRAINT ck_agent_artifacts_status CHECK (status IN ('ready','applied','rejected','archived')),
  CONSTRAINT ck_agent_artifacts_text_proposal CHECK (kind NOT IN ('novel_proposal','text_proposal') OR (source_content IS NOT NULL AND CHAR_LENGTH(TRIM(source_content)) > 0)),
  CONSTRAINT ck_agent_artifacts_time CHECK (updated_at >= created_at AND (applied_at IS NULL OR applied_at >= created_at)),
  CONSTRAINT fk_agent_artifacts_adopter FOREIGN KEY (applied_by) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_agent_artifacts_asset FOREIGN KEY (target_asset_id) REFERENCES assets (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_agent_artifacts_asset_workspace FOREIGN KEY (target_asset_id, workspace_id) REFERENCES assets (id, workspace_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_agent_artifacts_creator FOREIGN KEY (created_by) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_agent_artifacts_episode FOREIGN KEY (episode_id, workspace_id) REFERENCES episodes (id, workspace_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_agent_artifacts_generation FOREIGN KEY (generation_task_id) REFERENCES async_tasks (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_agent_artifacts_media FOREIGN KEY (media_id) REFERENCES media_files (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_agent_artifacts_media_asset FOREIGN KEY (media_asset_id) REFERENCES media_assets (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_agent_artifacts_project FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_agent_artifacts_shot FOREIGN KEY (target_shot_id) REFERENCES shot_scripts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_agent_artifacts_shot_workspace FOREIGN KEY (target_shot_id, workspace_id) REFERENCES shot_scripts (id, workspace_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_agent_artifacts_tool FOREIGN KEY (tool_call_id) REFERENCES agent_tool_calls (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_agent_artifacts_workspace FOREIGN KEY (workspace_id, project_id) REFERENCES project_workspaces (id, project_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE KEY `uk_agent_artifacts_result` (tool_call_id, result_index),
  KEY `idx_agent_artifacts_creation` (`project_id`, `kind`, `status`, `created_at`, `id`),
  KEY `idx_agent_artifacts_generation` (`generation_task_id`, `id`),
  KEY `idx_agent_artifacts_workspace` (`workspace_id`, `episode_id`, `id`)
) ENGINE=InnoDB CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC COLLATE utf8mb4_0900_ai_ci;

ALTER TABLE assets ADD CONSTRAINT fk_assets_current_version FOREIGN KEY(id, current_version_id) REFERENCES asset_versions (asset_id, id) ON DELETE RESTRICT ON UPDATE RESTRICT;

ALTER TABLE projects ADD CONSTRAINT fk_projects_active_workspace FOREIGN KEY(active_workspace_id, id) REFERENCES project_workspaces (id, project_id) ON DELETE RESTRICT ON UPDATE RESTRICT;
