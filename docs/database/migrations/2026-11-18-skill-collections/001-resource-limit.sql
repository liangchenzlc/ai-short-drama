-- Generated from the current AgentSkillVersion constraint.

ALTER TABLE agent_skill_versions DROP CHECK ck_agent_skill_version_package, ADD CONSTRAINT ck_agent_skill_version_package CHECK (JSON_TYPE(package_metadata) = 'OBJECT' AND JSON_TYPE(resources) = 'ARRAY' AND JSON_LENGTH(resources) <= 63);
