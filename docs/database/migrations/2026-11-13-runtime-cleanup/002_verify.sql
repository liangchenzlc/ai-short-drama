DELIMITER $$
DROP PROCEDURE IF EXISTS verify_runtime_cleanup$$
CREATE PROCEDURE verify_runtime_cleanup()
BEGIN
  IF COALESCE(@runtime_cleanup_prechecked,0) <> 1 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='runtime cleanup: run precheck in this connection first';
  END IF;
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema=DATABASE() AND table_name='agent_tool_calls'
      AND column_name='generation_task_id'
  ) OR EXISTS (
    SELECT 1 FROM information_schema.table_constraints
    WHERE constraint_schema=DATABASE() AND table_name='agent_tool_calls'
      AND constraint_name IN ('fk_agent_tool_calls_generation','uk_agent_tool_calls_generation')
  ) OR EXISTS (
    SELECT 1 FROM information_schema.statistics
    WHERE table_schema=DATABASE() AND table_name='agent_tool_calls'
      AND index_name='uk_agent_tool_calls_generation'
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='runtime cleanup: legacy association remains';
  END IF;
  IF (SELECT COUNT(*) FROM agent_tool_calls) <> @runtime_cleanup_call_count
     OR (SELECT COUNT(*) FROM async_tasks) <> @runtime_cleanup_task_count
     OR EXISTS (
       SELECT 1 FROM runtime_cleanup_settled b
       LEFT JOIN agent_tool_calls c ON c.id=b.id
       LEFT JOIN async_tasks t ON t.id=b.generation_task_id
       WHERE c.id IS NULL OR t.id IS NULL OR c.run_id<>b.run_id
         OR c.status<>b.status OR NOT(c.result <=> b.result) OR t.status<>b.task_status
     ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='runtime cleanup: historical receipts changed';
  END IF;
END$$
CALL verify_runtime_cleanup()$$
DROP PROCEDURE verify_runtime_cleanup$$
DELIMITER ;
SELECT 'ready' AS status;
