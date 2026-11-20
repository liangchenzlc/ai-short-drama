-- Stop API, scheduler and workers, keep this connection through 002_verify.sql.
SET @runtime_cleanup_prechecked = 0;
DELIMITER $$
DROP PROCEDURE IF EXISTS precheck_runtime_cleanup$$
CREATE PROCEDURE precheck_runtime_cleanup()
BEGIN
  IF (SELECT COUNT(*) FROM information_schema.columns
      WHERE table_schema=DATABASE() AND table_name='agent_tool_calls'
        AND column_name='generation_task_id' AND column_type='bigint unsigned'
        AND is_nullable='YES' AND column_default IS NULL AND extra='') <> 1
     OR (SELECT COUNT(*) FROM information_schema.key_column_usage
         WHERE constraint_schema=DATABASE() AND table_name='agent_tool_calls'
           AND constraint_name='fk_agent_tool_calls_generation') <> 1
     OR NOT EXISTS (
       SELECT 1 FROM information_schema.key_column_usage k
       JOIN information_schema.referential_constraints r
         ON r.constraint_schema=k.constraint_schema AND r.constraint_name=k.constraint_name
         AND r.table_name=k.table_name
       WHERE k.constraint_schema=DATABASE() AND k.table_name='agent_tool_calls'
         AND k.constraint_name='fk_agent_tool_calls_generation'
         AND k.column_name='generation_task_id' AND k.ordinal_position=1
         AND k.referenced_table_schema=DATABASE() AND k.referenced_table_name='async_tasks'
         AND k.referenced_column_name='id' AND r.delete_rule='RESTRICT' AND r.update_rule='RESTRICT'
     )
     OR (SELECT COUNT(*) FROM information_schema.statistics
         WHERE table_schema=DATABASE() AND table_name='agent_tool_calls'
           AND index_name='uk_agent_tool_calls_generation') <> 1
     OR NOT EXISTS (
       SELECT 1 FROM information_schema.statistics
       WHERE table_schema=DATABASE() AND table_name='agent_tool_calls'
         AND index_name='uk_agent_tool_calls_generation' AND column_name='generation_task_id'
         AND non_unique=0 AND seq_in_index=1 AND sub_part IS NULL
         AND index_type='BTREE' AND is_visible='YES' AND expression IS NULL
     )
     OR (SELECT COUNT(*) FROM information_schema.statistics
         WHERE table_schema=DATABASE() AND table_name='agent_tool_calls'
           AND column_name='generation_task_id') <> 1
     OR (SELECT COUNT(*) FROM information_schema.key_column_usage
         WHERE constraint_schema=DATABASE() AND table_name='agent_tool_calls'
           AND column_name='generation_task_id' AND referenced_table_name IS NOT NULL) <> 1
  THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='runtime cleanup: legacy association schema mismatch';
  END IF;

  IF EXISTS (
    SELECT 1 FROM agent_tool_calls c LEFT JOIN async_tasks t ON t.id=c.generation_task_id
    WHERE c.generation_task_id IS NOT NULL AND (
      c.status NOT IN ('succeeded','failed','rejected','cancelled')
      OR COALESCE(JSON_EXTRACT(c.result,'$.settled') = CAST('true' AS JSON), FALSE) = FALSE
      OR t.id IS NULL OR t.status NOT IN ('succeeded','failed','cancelled')
    )
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='runtime cleanup: unsettled legacy associations';
  END IF;

  DROP TEMPORARY TABLE IF EXISTS runtime_cleanup_settled;
  CREATE TEMPORARY TABLE runtime_cleanup_settled AS
    SELECT c.id,c.run_id,c.generation_task_id,c.status,c.result,t.status AS task_status
    FROM agent_tool_calls c JOIN async_tasks t ON t.id=c.generation_task_id;
  SET @runtime_cleanup_call_count = (SELECT COUNT(*) FROM agent_tool_calls);
  SET @runtime_cleanup_task_count = (SELECT COUNT(*) FROM async_tasks);
  SET @runtime_cleanup_prechecked = 1;
END$$
CALL precheck_runtime_cleanup()$$
DROP PROCEDURE precheck_runtime_cleanup$$
DELIMITER ;

-- Save this result, including nonempty settled associations, with the external database backup.
SELECT * FROM runtime_cleanup_settled ORDER BY id;
SELECT DATABASE() AS database_name, COUNT(*) AS settled_associations,
       @runtime_cleanup_call_count AS tool_calls, @runtime_cleanup_task_count AS generation_tasks
FROM runtime_cleanup_settled;
