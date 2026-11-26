CREATE TABLE `agent_director_plans` (
  `task_id` BIGINT UNSIGNED NOT NULL,
  `document` JSON NOT NULL DEFAULT (JSON_OBJECT()),
  `queued_at` DATETIME(6) NULL,
  PRIMARY KEY (`task_id`),
  CONSTRAINT ck_director_plans_document CHECK (JSON_TYPE(document) = 'OBJECT'),
  CONSTRAINT fk_director_plans_task FOREIGN KEY (task_id) REFERENCES agent_tasks (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  KEY `idx_director_plans_queue` (`queued_at`, `task_id`)
) ENGINE=InnoDB CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC COLLATE utf8mb4_0900_ai_ci;
