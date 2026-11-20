# Agent runtime legacy settlement cleanup

Remove `agent_tool_calls.generation_task_id`, its foreign key `fk_agent_tool_calls_generation`, and its unique index `uk_agent_tool_calls_generation`. The retired tool-call collector has no current production admission path; current assistant media generation is linked and settled through `agent_media_requests`.

Only the legacy tool-call association is removed. Tool receipts, Runs, original generation tasks, and generation records remain. Keep `agent_media_requests.generation_task_id`, `agent_artifacts.generation_task_id`, and real artifact adoption behavior.

## Execution

1. Back up the complete target database and verify that the backup can be restored. Stop all writers, including API processes, the scheduler, and Workers.
2. Connect to the target database with a MySQL 8.0.21+ client. Use **one SQL connection** to run `000_precheck.sql`, `001_drop_native_settlement.sql`, and `002_verify.sql`, in that order. Stop immediately on any error; do not use `--force`. Review and save the precheck output before running the destructive step.
3. The precheck requires a nullable `BIGINT UNSIGNED` column with no default or extra attributes; the named single-column foreign key must reference this database's `async_tasks.id`, with RESTRICT on both update and delete. The named unique index must be a visible single-column BTREE index, and no additional index or foreign key may use the column. Every legacy association must have both a terminal tool call and a terminal generation task, with receipt `settled` equal to JSON boolean `true`. Missing, unsettled, and pending associations block migration. Investigate and resolve the original tasks; do not fabricate settled states to bypass the precheck.
4. Nonempty settled associations are printed and copied into the connection-local temporary table `runtime_cleanup_settled`. Save that output with the external backup as the audit record before deleting the association column. This temporary table is not a new business table.
5. The destructive step uses one ALTER. Verification requires the legacy column, foreign key, and unique index to be absent; tool-call and generation-task row counts must be unchanged. Original associated receipts, Run ownership, and task statuses must also be unchanged. The final result must be `ready`.
6. Deploy matching API, scheduler, and Worker code before resuming writes.

DDL implicitly commits. A transaction rollback cannot restore deleted associations. **Rollback is possible only from the complete, verified pre-migration backup.** This migration provides no inferred backfill. If a step fails, keep writers stopped, preserve the SQL connection and failure state, and inspect which DDL statements executed before deciding how to proceed. Do not blindly rerun the destructive script.

Isolated MySQL regression tests cover rejection of unsettled or running associations, rejection of mismatched schema, auditing of settled associations, and preservation of original receipts. This directory does not claim that the application database has been migrated. The controller coordinates backup and application-database execution after review.
