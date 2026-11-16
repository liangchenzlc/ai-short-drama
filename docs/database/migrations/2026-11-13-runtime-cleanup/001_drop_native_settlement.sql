-- Requires successful 000_precheck.sql in this connection with all writers stopped.
DELIMITER $$
DROP PROCEDURE IF EXISTS drop_native_settlement$$
CREATE PROCEDURE drop_native_settlement()
BEGIN
  IF COALESCE(@runtime_cleanup_prechecked,0) <> 1 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='runtime cleanup: run precheck in this connection first';
  END IF;
  ALTER TABLE agent_tool_calls
    DROP FOREIGN KEY fk_agent_tool_calls_generation,
    DROP INDEX uk_agent_tool_calls_generation,
    DROP COLUMN generation_task_id;
END$$
CALL drop_native_settlement()$$
DROP PROCEDURE drop_native_settlement$$
DELIMITER ;
