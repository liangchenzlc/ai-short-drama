-- Stop API, scheduler and workers; keep this connection through 002_verify.sql.
SET @task_plan_prechecked = 0;
DELIMITER $$
DROP PROCEDURE IF EXISTS precheck_task_plan$$
CREATE PROCEDURE precheck_task_plan()
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema=DATABASE() AND table_name='agent_tasks' AND column_name='plan'
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='task plan: plan column must be absent';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.table_constraints t
    JOIN information_schema.check_constraints c
      ON c.constraint_schema=t.constraint_schema AND c.constraint_name=t.constraint_name
    WHERE t.constraint_schema=DATABASE() AND t.table_name='agent_tasks'
      AND t.constraint_name='ck_agent_tasks_objects' AND t.enforced='YES'
      AND REGEXP_REPLACE(LOWER(REPLACE(REPLACE(c.check_clause,'_utf8mb4',''),CHAR(92),'')),'[`()[:space:]]','') =
        'json_typeselected_skills=''array''andjson_typeeffective_state=''object''andjson_typemedia_usage=''object'''
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='task plan: existing object constraint mismatch';
  END IF;
  DROP TEMPORARY TABLE IF EXISTS task_plan_baseline;
  CREATE TEMPORARY TABLE task_plan_baseline AS SELECT * FROM agent_tasks;
  SET @task_plan_count = (SELECT COUNT(*) FROM task_plan_baseline);
  SET @task_plan_prechecked = 1;
END$$
CALL precheck_task_plan()$$
DROP PROCEDURE precheck_task_plan$$
DELIMITER ;
SELECT DATABASE() AS database_name, COUNT(*) AS tasks FROM task_plan_baseline;
