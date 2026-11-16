DELIMITER $$
DROP PROCEDURE IF EXISTS verify_task_plan$$
CREATE PROCEDURE verify_task_plan()
BEGIN
  IF COALESCE(@task_plan_prechecked,0) <> 1 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='task plan: run precheck in this connection first';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema=DATABASE() AND table_name='agent_tasks' AND column_name='plan'
      AND data_type='json' AND is_nullable='NO' AND extra='DEFAULT_GENERATED'
      AND REGEXP_REPLACE(LOWER(REPLACE(REPLACE(column_default,'_utf8mb4',''),CHAR(92),'')),'[`()[:space:]]','') = 'json_object''steps'',json_array'
  ) OR NOT EXISTS (
    SELECT 1 FROM information_schema.table_constraints t
    JOIN information_schema.check_constraints c
      ON c.constraint_schema=t.constraint_schema AND c.constraint_name=t.constraint_name
    WHERE t.constraint_schema=DATABASE() AND t.table_name='agent_tasks'
      AND t.constraint_name='ck_agent_tasks_objects' AND t.enforced='YES'
      AND REGEXP_REPLACE(LOWER(REPLACE(REPLACE(c.check_clause,'_utf8mb4',''),CHAR(92),'')),'[`()[:space:]]','') =
        'json_typeselected_skills=''array''andjson_typeeffective_state=''object''andjson_typemedia_usage=''object''andjson_typeplan=''object'''
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='task plan: target schema mismatch';
  END IF;
  IF (SELECT COUNT(*) FROM agent_tasks) <> @task_plan_count
     OR EXISTS (
       SELECT 1 FROM task_plan_baseline b LEFT JOIN agent_tasks t ON t.id=b.id
       WHERE t.id IS NULL OR t.conversation_id<>b.conversation_id OR t.goal<>b.goal
         OR t.status<>b.status OR t.phase<>b.phase OR t.row_version<>b.row_version
         OR t.plan_revision<>b.plan_revision OR t.input_revision<>b.input_revision
         OR t.applied_input_revision<>b.applied_input_revision OR t.control_seq<>b.control_seq
         OR t.applied_control_seq<>b.applied_control_seq OR t.control_state<>b.control_state
         OR NOT(t.execution_target <=> b.execution_target)
         OR NOT(t.context_snapshot <=> b.context_snapshot)
         OR NOT(t.selected_skills <=> b.selected_skills) OR NOT(t.effective_state <=> b.effective_state)
         OR NOT(t.media_usage <=> b.media_usage) OR NOT(t.error <=> b.error)
         OR t.created_at<>b.created_at OR t.updated_at<>b.updated_at
         OR NOT(t.plan <=> JSON_OBJECT('steps', JSON_ARRAY()))
     ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='task plan: historical tasks changed';
  END IF;
END$$
CALL verify_task_plan()$$
DROP PROCEDURE verify_task_plan$$
DELIMITER ;
SELECT 'ready' AS status;
