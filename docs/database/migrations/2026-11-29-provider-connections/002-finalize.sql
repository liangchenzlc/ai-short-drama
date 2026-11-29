ALTER TABLE ai_model_configs
  MODIFY connection_id BIGINT UNSIGNED NOT NULL,
  ADD KEY idx_ai_model_connection (owner_user_id, connection_id),
  ADD KEY idx_ai_model_owner_type (owner_user_id, service_type, is_deleted, id),
  ADD CONSTRAINT fk_ai_model_connection FOREIGN KEY (owner_user_id, connection_id)
    REFERENCES ai_provider_connections (owner_user_id, id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  DROP CHECK ck_ai_required_text,
  ADD CONSTRAINT ck_ai_required_text CHECK (
    CHAR_LENGTH(TRIM(name)) > 0 AND CHAR_LENGTH(TRIM(model_key)) > 0
  ),
  DROP INDEX uk_ai_model_create, DROP COLUMN create_key, DROP COLUMN create_hash,
  DROP COLUMN provider, DROP COLUMN base_url,
  DROP COLUMN apikey, DROP COLUMN runtime_credentials_cipher;
