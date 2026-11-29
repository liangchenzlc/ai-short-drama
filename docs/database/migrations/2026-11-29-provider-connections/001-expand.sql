CREATE TABLE ai_provider_connections (
	id BIGINT UNSIGNED NOT NULL,
	owner_user_id BIGINT UNSIGNED NOT NULL,
	preset_key VARCHAR(120) COLLATE utf8mb4_0900_bin NOT NULL,
	display_name VARCHAR(120) NOT NULL,
	base_url VARCHAR(2048) NOT NULL,
	api_key_cipher TEXT,
	extra_credentials_cipher MEDIUMTEXT,
	credential_fields JSON,
	row_version BIGINT UNSIGNED NOT NULL DEFAULT 1,
	created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	PRIMARY KEY (id),
	CONSTRAINT uk_ai_connection_owner UNIQUE (owner_user_id, id),
	CONSTRAINT fk_ai_provider_connections_owner_user_id FOREIGN KEY(owner_user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
);

CREATE TABLE ai_model_config_receipts (
	id BIGINT UNSIGNED NOT NULL,
	owner_user_id BIGINT UNSIGNED NOT NULL,
	operation VARCHAR(16) COLLATE utf8mb4_0900_bin NOT NULL,
	request_key VARCHAR(64) COLLATE utf8mb4_0900_bin NOT NULL,
	request_hash VARCHAR(64) COLLATE utf8mb4_0900_bin NOT NULL,
	result JSON NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uk_ai_config_receipt UNIQUE (owner_user_id, operation, request_key),
	CONSTRAINT fk_ai_model_config_receipts_owner_user_id FOREIGN KEY(owner_user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
);

ALTER TABLE ai_model_configs ADD COLUMN connection_id BIGINT UNSIGNED NULL;
