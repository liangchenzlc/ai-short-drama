-- Run after 2026-11-30-home-prompt/001-project-documents.sql.
ALTER TABLE `projects`
  ADD COLUMN `prompt_request_key` CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
  ADD COLUMN `prompt_admission` JSON NULL,
  ADD CONSTRAINT `uk_projects_prompt_request` UNIQUE (`owner_user_id`, `prompt_request_key`);

CREATE TABLE `project_prompt_uploads` (
  `id` BIGINT UNSIGNED NOT NULL,
  `owner_user_id` BIGINT UNSIGNED NOT NULL,
  `expires_at` DATETIME(6) NOT NULL,
  `storage_locator` VARCHAR(700) COLLATE utf8mb4_0900_bin NOT NULL,
  `facts` JSON NOT NULL,
  PRIMARY KEY (`id`),
  CONSTRAINT fk_project_prompt_uploads_owner_user_id FOREIGN KEY (owner_user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  KEY `idx_project_prompt_upload_expiry` (`expires_at`)
) ENGINE=InnoDB CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC COLLATE utf8mb4_0900_ai_ci;
