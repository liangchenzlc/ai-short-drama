DELIMITER $$
DROP PROCEDURE IF EXISTS add_task_plan$$
CREATE PROCEDURE add_task_plan()
BEGIN
  IF COALESCE(@task_plan_prechecked,0) <> 1 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='task plan: run precheck in this connection first';
  END IF;
  ALTER TABLE agent_tasks
    ADD COLUMN plan JSON NOT NULL DEFAULT (JSON_OBJECT('steps', JSON_ARRAY())) AFTER plan_revision,
    DROP CHECK ck_agent_tasks_objects,
    ADD CONSTRAINT ck_agent_tasks_objects CHECK (
      JSON_TYPE(selected_skills) = 'ARRAY' AND JSON_TYPE(effective_state) = 'OBJECT'
      AND JSON_TYPE(media_usage) = 'OBJECT' AND JSON_TYPE(plan) = 'OBJECT'
    );
END$$
CALL add_task_plan()$$
DROP PROCEDURE add_task_plan$$
DELIMITER ;
