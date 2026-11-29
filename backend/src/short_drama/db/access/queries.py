from sqlalchemy import event
from sqlalchemy.orm import Session

from short_drama.core.exceptions import WorkflowError
from short_drama.db.access.policies.canvas_recycle_access import recycle_scope
from short_drama.db.access.predicates import _scope_options, invocation_scope_options
from short_drama.db.scope.resource_scope import (
    require_project as require_project,
)
from short_drama.db.scope.resource_scope import (
    scope_of as scope_of,
)
from short_drama.domain import (
    AGENT_TABLES,
    CANVAS_TABLES,
    Base,
)


@event.listens_for(Session, "do_orm_execute")
def restrict_queries(state):
    from short_drama.db.access.policies.agent_skill_access import guard_skill_bulk
    from short_drama.db.access.policies.asset_version_access import guard_version_bulk

    guard_skill_bulk(state)
    guard_version_bulk(state)
    actor = state.session.info.get("actor")
    if not actor:
        return
    if not state.is_orm_statement:
        raise WorkflowError(
            "unscoped_query_forbidden", "Use scoped ORM queries for account data", 403
        )
    if (state.is_update or state.is_delete) and any(
        mapper.local_table.name in {"project_workspaces", "episode_script_revisions"}
        or "workspace_id" in mapper.local_table.c
        for mapper in state.all_mappers
    ):
        raise WorkflowError(
            "guarded_workspace_bulk_write", "工作台内容须经项目锁和当前身份检查", 403
        )
    if (state.is_update or state.is_delete) and any(
        mapper.local_table.name in CANVAS_TABLES for mapper in state.all_mappers
    ):
        raise WorkflowError(
            "guarded_canvas_bulk_write", "Canvas records require checked entity writes", 403
        )
    if (state.is_update or state.is_delete) and any(
        mapper.local_table.name in AGENT_TABLES for mapper in state.all_mappers
    ):
        raise WorkflowError(
            "guarded_agent_bulk_write", "Agent records require checked entity writes", 403
        )
    if (state.is_update or state.is_delete) and any(
        mapper.local_table.name in {"image_groups", "image_group_items", "image_operations"}
        for mapper in state.all_mappers
    ):
        raise WorkflowError("guarded_image_bulk_write", "图片组必须通过版本检查后逐条修改", 403)
    if state.is_update:
        protected = {
            "owner_user_id",
            "scope_user_id",
            "project_id",
            "workspace_id",
            "active_workspace_id",
            "initiated_by",
            "user_id",
            "media_id",
            "asset_id",
            "reference_media_ids",
            "first_frame_media_id",
            "last_frame_media_id",
            "output_media_id",
            "current_media_id",
            "current_version_id",
            "proxy_media_id",
            "created_by",
            "published_at",
        }
        if any(
            getattr(column, "key", column) in protected for column in state.statement._values or {}
        ):
            raise WorkflowError(
                "guarded_bulk_write", "Ownership and references require checked writes", 403
            )
    if state.is_select or state.is_update or state.is_delete:
        receipt_id = state.execution_options.get("assistant_deletion_receipt_id")
        if receipt_id is not None and (
            not state.is_select
            or type(receipt_id) is not int
            or receipt_id <= 0
            or {mapper.local_table.name for mapper in state.all_mappers} != {"agent_conversations"}
        ):
            raise WorkflowError(
                "invalid_deletion_receipt_query", "删除回执只允许查询本人指定的全局会话", 403
            )
        state.statement = state.statement.options(
            *_scope_options(
                actor.user_id,
                tuple(Base.registry.mappers),
                recycle_scope(state.session),
                receipt_id,
                state.session.info.get("native_restore_scope"),
                state.session.info.get("project_recycle_scope") if state.is_select else None,
            )
        )
        invocation_scope = state.session.info.get("invocation_scope")
        if invocation_scope is not None:
            state.statement = state.statement.options(
                *invocation_scope_options(
                    invocation_scope.project_ids, tuple(Base.registry.mappers)
                )
            )
