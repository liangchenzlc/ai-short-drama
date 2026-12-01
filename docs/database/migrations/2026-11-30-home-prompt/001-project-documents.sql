-- MySQL 8 · 保留首页上传的 TXT / Markdown 原件；不改写数据、不新增表。
ALTER TABLE `media_files`
  DROP CHECK `ck_media_format`,
  ADD CONSTRAINT `ck_media_format` CHECK (
    `format_code` = 'demo:image' OR `format_code` LIKE 'image/%'
    OR `format_code` LIKE 'video/%' OR `format_code` LIKE 'audio/%'
    OR `format_code` IN ('text/plain', 'text/markdown')
  );

ALTER TABLE `media_assets`
  DROP CHECK `ck_media_assets_type`,
  ADD CONSTRAINT `ck_media_assets_type` CHECK (`media_type` IN ('image', 'video', 'audio', 'document'));

ALTER TABLE `agent_attachments`
  DROP CHECK `ck_agent_attachment_content`,
  ADD CONSTRAINT `ck_agent_attachment_content` CHECK (
    (`kind` = 'text' AND `text_content` IS NOT NULL)
    OR (`kind` <> 'text' AND `media_id` IS NOT NULL)
  );
