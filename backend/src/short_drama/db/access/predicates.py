from functools import lru_cache

from sqlalchemy import and_, false, or_, select
from sqlalchemy.orm import Mapper, with_loader_criteria
from sqlalchemy.orm.interfaces import ORMOption

from short_drama.db.access.policies.canvas_recycle_access import CanvasRecycleScope
from short_drama.db.access.policies.native_restore_access import NativeRestoreScope
from short_drama.db.access.policies.project_recycle_access import ProjectRecycleScope
from short_drama.db.scope.resource_scope import (
    require_project as require_project,
)
from short_drama.db.scope.resource_scope import (
    scope_of as scope_of,
)
from short_drama.domain import (
    CANVAS_PRIVATE_TABLES,
    Base,
)


def project_ids(user_id, *, include_archived=False):
    projects = Base.metadata.tables["projects"].alias("allowed_projects")
    return select(projects.c.id).where(
        True if include_archived else projects.c.archived_at.is_(None),
        projects.c.owner_user_id == user_id,
    )


def allowed_ids(name, user_id):
    table = Base.metadata.tables[name].alias(f"allowed_{name}")
    return select(table.c.id).where(condition(table, user_id))


def workspace_ids(user_id):
    workspaces = Base.metadata.tables["project_workspaces"].alias("allowed_workspaces")
    projects = Base.metadata.tables["projects"].alias("workspace_projects")
    return (
        select(workspaces.c.id)
        .select_from(workspaces.join(projects, projects.c.id == workspaces.c.project_id))
        .where(
            workspaces.c.deleted_at.is_(None),
            projects.c.archived_at.is_(None),
            projects.c.owner_user_id == user_id,
        )
    )


def condition(table, user_id):
    ordinary = _condition(table, user_id)
    name = table.original.name if hasattr(table, "original") else table.name
    if name == "shot_scripts":
        ordinary = and_(ordinary, table.c.episode_id.in_(allowed_ids("episodes", user_id)))
    if name in {"shot_images", "shot_videos"}:
        ordinary = and_(ordinary, table.c.shot_id.in_(allowed_ids("shot_scripts", user_id)))
    if name == "image_groups":
        ordinary = and_(
            ordinary,
            or_(table.c.asset_id.is_(None), table.c.asset_id.in_(allowed_ids("assets", user_id))),
            or_(
                table.c.shot_id.is_(None), table.c.shot_id.in_(allowed_ids("shot_scripts", user_id))
            ),
        )
    if "workspace_id" in table.c:
        workspace_scope = table.c.workspace_id.in_(workspace_ids(user_id))
        if name == "agent_artifacts":
            projects = Base.metadata.tables["projects"]
            workspace_scope = or_(
                workspace_scope,
                and_(
                    table.c.workspace_id.is_(None),
                    table.c.episode_id.is_(None),
                    table.c.project_id.in_(
                        select(projects.c.id).where(projects.c.workspace_mode == "infinite_canvas")
                    ),
                ),
            )
        return and_(
            ordinary,
            workspace_scope,
            table.c.deleted_at.is_(None) if "deleted_at" in table.c else True,
        )
    return ordinary


def _condition(table, user_id):
    name = table.original.name if hasattr(table, "original") else table.name
    c = table.c
    if name == "project_workspaces":
        return and_(c.project_id.in_(project_ids(user_id)), c.deleted_at.is_(None))
    if name == "image_group_items":
        return c.group_id.in_(allowed_ids("image_groups", user_id))
    if name == "media_assets":
        return c.media_id.in_(allowed_ids("media_files", user_id))
    if name == "image_operations":
        return and_(
            c.created_by == user_id,
            c.item_id.in_(allowed_ids("image_group_items", user_id)),
        )
    if name == "canvas_style_media_references":
        return c.style_id.in_(allowed_ids("canvas_style_profiles", user_id))
    if name == "canvas_local_jobs":
        return and_(
            c.user_id == user_id,
            or_(c.project_id.is_(None), c.project_id.in_(project_ids(user_id))),
        )
    if name in {
        "canvas_workspace_user_states",
        "canvas_style_preferences",
        "canvas_model_catalogs",
        "canvas_channel_models",
        "canvas_library_folders",
        "canvas_project_folders",
        "canvas_project_folder_items",
        "canvas_resource_deletions",
        "canvas_creation_attempts",
        "canvas_creation_resources",
    }:
        return c.user_id == user_id
    if name == "canvas_library_assets":
        return and_(
            c.user_id == user_id,
            or_(c.project_id.is_(None), c.project_id.in_(project_ids(user_id))),
        )
    if name in {"canvas_library_asset_references", "canvas_library_folder_items"}:
        return c.library_asset_id.in_(allowed_ids("canvas_library_assets", user_id))
    if name in {"canvas_resource_chunks", "canvas_resource_copy_sources"}:
        return c.upload_id.in_(allowed_ids("canvas_resource_uploads", user_id))
    if name == "canvas_resource_uploads":
        return and_(
            c.user_id == user_id,
            or_(c.scope_user_id == user_id, c.project_id.in_(project_ids(user_id))),
        )
    if name == "canvas_task_bindings":
        return and_(c.initiated_by == user_id, c.project_id.in_(project_ids(user_id)))
    if name in {"canvas_task_media_references", "canvas_task_text_deltas", "canvas_results"}:
        return and_(
            c.task_binding_id.in_(allowed_ids("canvas_task_bindings", user_id)),
            c.created_by == user_id,
            c.project_id.in_(project_ids(user_id)),
        )
    if name in CANVAS_PRIVATE_TABLES:
        owner = c.actor_user_id if name == "canvas_write_receipts" else c.user_id
        return and_(
            owner == user_id,
            c.project_id.in_(
                project_ids(user_id, include_archived=name == "canvas_write_receipts")
            ),
        )
    if name == "user_creation_drafts":
        return and_(c.user_id == user_id, c.project_id.in_(project_ids(user_id)))
    # Private execution data never inherits the ordinary shared-project predicate.
    if name == "agent_conversations":
        return and_(
            c.owner_user_id == user_id,
            c.status != "deleted",
            or_(
                and_(c.scope_version == 3, c.project_id.is_(None)),
                c.project_id.in_(project_ids(user_id)),
            ),
        )
    if name == "agent_tasks":
        return c.conversation_id.in_(allowed_ids("agent_conversations", user_id))
    if name == "agent_memory_items":
        return c.owner_user_id == user_id
    if name in {"agent_memory_revisions", "agent_memory_sources", "agent_memory_forget_rules"}:
        return c.memory_id.in_(allowed_ids("agent_memory_items", user_id))
    if name in {"agent_conversation_summaries", "agent_memory_jobs"}:
        return and_(
            c.owner_user_id == user_id,
            c.conversation_id.in_(allowed_ids("agent_conversations", user_id)),
        )
    if name in {
        "agent_task_inputs",
        "agent_task_requirements",
        "agent_task_controls",
        "agent_director_plans",
        "agent_operations",
        "agent_media_requests",
        "agent_graph_checkpoints",
        "agent_graph_writes",
    }:
        return c.task_id.in_(allowed_ids("agent_tasks", user_id))
    if name in {
        "agent_messages",
        "agent_runs",
        "agent_events",
        "agent_discussion_revisions",
        "agent_batch_undos",
    }:
        return c.conversation_id.in_(allowed_ids("agent_conversations", user_id))
    if name in {"agent_turns", "agent_tool_calls", "agent_execution_scopes"}:
        return c.run_id.in_(allowed_ids("agent_runs", user_id))
    if name == "agent_artifacts":
        return and_(c.created_by == user_id, c.project_id.in_(project_ids(user_id)))
    if name == "agent_skill_versions":
        return or_(c.owner_user_id == user_id, c.owner_user_id.is_(None))
    if name in {
        "agent_skills",
        "agent_preferences",
        "agent_skill_settings",
        "business_tool_invocations",
        "mcp_access_tokens",
    }:
        return c.owner_user_id == user_id
    if name == "agent_attachments":
        return and_(
            c.owner_user_id == user_id,
            c.conversation_id.in_(allowed_ids("agent_conversations", user_id)),
        )
    if name in {"async_tasks", "generation_batches"}:
        return and_(
            c.initiated_by == user_id,
            or_(c.scope_user_id == user_id, c.project_id.in_(project_ids(user_id))),
        )
    if name == "project_render_jobs":
        return and_(
            c.initiated_by == user_id,
            c.assembly_id.in_(allowed_ids("project_assemblies", user_id)),
        )
    if name == "project_assembly_clips":
        return c.assembly_id.in_(allowed_ids("project_assemblies", user_id))
    if name in {"script_shot_records"}:
        return and_(
            c.created_by == user_id,
            c.episode_id.in_(allowed_ids("episodes", user_id)),
            c.shot_id.in_(allowed_ids("shot_scripts", user_id)),
        )
    if name in {"media_files", "canvas_binary_resources"}:
        return or_(
            c.scope_user_id == user_id,
            and_(
                or_(c.created_by == user_id, c.published_at.is_not(None)),
                c.project_id.in_(project_ids(user_id)),
            ),
        )
    if name == "projects":
        return and_(c.archived_at.is_(None), c.owner_user_id == user_id)
    if name == "assets":
        return and_(c.project_id.in_(project_ids(user_id)), c.deleted_at.is_(None))
    if name in {
        "ai_model_configs",
        "ai_provider_connections",
        "ai_model_config_receipts",
        "project_prompt_uploads",
    }:
        return c.owner_user_id == user_id
    if "scope_user_id" in c:
        return (
            or_(c.scope_user_id == user_id, c.project_id.in_(project_ids(user_id)))
            if "project_id" in c
            else c.scope_user_id == user_id
        )
    if name == "users":
        return c.id == user_id
    if name in {
        "user_sessions",
        "email_challenges",
        "user_model_preferences",
    }:
        return c.user_id == user_id
    if name == "audit_events":
        return or_(
            and_(
                c.project_id.in_(project_ids(user_id)),
                or_(
                    c.actor_user_id == user_id,
                    c.object_type.not_in(
                        [
                            *CANVAS_PRIVATE_TABLES,
                            "async_tasks",
                            "ai_generation_records",
                            "generation_batches",
                            "generation_batch_items",
                            "agent_artifacts",
                            "asset_image_candidates",
                            "media_assets",
                            "project_render_jobs",
                            "project_scripts",
                            "media_files",
                            "canvas_binary_resources",
                            "script_shot_records",
                            "user_creation_drafts",
                            "image_operations",
                        ]
                    ),
                    c.action.in_(["publish", "work_update"]),
                ),
            ),
            and_(c.project_id.is_(None), c.actor_user_id == user_id),
        )
    if name in {"email_outbox", "auth_rate_limits"}:
        return false()
    if "project_id" in c:
        return c.project_id.in_(project_ids(user_id))
    if "workspace_id" in c:
        return True
    for field, parent in [
        ("episode_id", "episodes"),
        ("shot_id", "shot_scripts"),
        ("assembly_id", "project_assemblies"),
        ("asset_id", "assets"),
        ("task_id", "async_tasks"),
        ("record_id", "ai_generation_records"),
        ("batch_id", "generation_batches"),
    ]:
        if field in c:
            return c[field].in_(allowed_ids(parent, user_id))
    # New resources must explicitly define their access path.
    return false()


def _recycle_condition(table, user_id: int, scope: CanvasRecycleScope | None):
    ordinary = condition(table, user_id)
    if scope is None:
        return ordinary
    allowed = project_ids(user_id, include_archived=True)
    if table.name == "projects":
        archived = and_(
            table.c.id == scope.project_id,
            table.c.id.in_(allowed),
            table.c.workspace_mode == "infinite_canvas",
        )
    elif table.name == "project_canvases":
        archived = and_(
            table.c.project_id == scope.project_id,
            table.c.id == scope.canvas_id,
            table.c.project_id.in_(allowed),
        )
    elif scope.include_document and table.name in {
        "canvas_nodes",
        "canvas_edges",
        "canvas_director_scenes",
        "canvas_timelines",
        "canvas_user_states",
        "canvas_node_user_states",
    }:
        archived = and_(
            table.c.project_id == scope.project_id,
            table.c.canvas_id == scope.canvas_id,
            table.c.project_id.in_(allowed),
            table.c.user_id == user_id if table.name in CANVAS_PRIVATE_TABLES else True,
        )
    elif scope.resource_id is not None and table.name in {"media_files", "canvas_binary_resources"}:
        archived = and_(
            table.c.id == scope.resource_id,
            table.c.project_id == scope.project_id,
            table.c.project_id.in_(allowed),
            or_(table.c.created_by == user_id, table.c.published_at.is_not(None)),
        )
    else:
        return ordinary
    return or_(ordinary, archived)


@lru_cache(maxsize=128)
def _scope_options(
    user_id: int,
    mappers: tuple[Mapper, ...],
    restore: CanvasRecycleScope | None = None,
    deletion_receipt_id: int | None = None,
    native_restore: NativeRestoreScope | None = None,
    project_recycle: ProjectRecycleScope | None = None,
) -> tuple[ORMOption, ...]:
    # Cache SQL expressions, not ownership or archive state.
    options = []
    for mapper in mappers:
        table = mapper.local_table
        c = table.c
        predicate = _native_restore_condition(table, user_id, restore, native_restore)
        if project_recycle is not None and table.name == "projects":
            predicate = and_(
                c.owner_user_id == user_id,
                c.archived_at.is_not(None),
                True if project_recycle.project_id is None else c.id == project_recycle.project_id,
            )
        if deletion_receipt_id is not None and table.name == "agent_conversations":
            predicate = or_(
                predicate,
                and_(
                    c.id == deletion_receipt_id,
                    c.owner_user_id == user_id,
                    c.scope_version == 3,
                    or_(c.project_id.is_(None), c.project_id.in_(project_ids(user_id))),
                ),
            )
        options.append(with_loader_criteria(mapper.class_, predicate, include_aliases=True))
    return tuple(options)


def _native_restore_condition(table, user_id, recycle, native):
    ordinary = _recycle_condition(table, user_id, recycle)
    if (
        native is None
        or table.name != native.table
        or table.name not in {"episodes", "assets", "shot_scripts"}
    ):
        return ordinary
    workspaces = Base.metadata.tables["project_workspaces"].alias("native_restore_workspace")
    return or_(
        ordinary,
        and_(
            table.c.id.in_(native.identifiers),
            table.c.workspace_id == native.workspace_id,
            table.c.workspace_id.in_(
                select(workspaces.c.id).where(
                    workspaces.c.project_id.in_(project_ids(user_id)),
                    workspaces.c.deleted_at.is_(None),
                )
            ),
        ),
    )


def invocation_condition(table, projects: frozenset[int]):
    """可信调用项目交集同时约束实体读取、列表及其总数。"""
    if table.name == "projects":
        return table.c.id.in_(projects)
    if "project_id" in table.c:
        return table.c.project_id.in_(projects)
    if "workspace_id" in table.c:
        workspaces = Base.metadata.tables["project_workspaces"]
        return table.c.workspace_id.in_(
            select(workspaces.c.id).where(workspaces.c.project_id.in_(projects))
        )
    for field, parent in (
        ("episode_id", "episodes"),
        ("group_id", "image_groups"),
        ("shot_id", "shot_scripts"),
        ("asset_id", "assets"),
        ("assembly_id", "project_assemblies"),
        ("task_id", "async_tasks"),
        ("record_id", "ai_generation_records"),
        ("batch_id", "generation_batches"),
    ):
        if field in table.c and not table.name.startswith("agent_"):
            parent_table = Base.metadata.tables[parent]
            return table.c[field].in_(
                select(parent_table.c.id).where(invocation_condition(parent_table, projects))
            )
    return True


@lru_cache(maxsize=128)
def invocation_scope_options(
    projects: frozenset[int], mappers: tuple[Mapper, ...]
) -> tuple[ORMOption, ...]:
    return tuple(
        with_loader_criteria(
            mapper.class_,
            invocation_condition(mapper.local_table, projects),
            include_aliases=True,
        )
        for mapper in mappers
        if (
            mapper.local_table.name == "projects"
            or "project_id" in mapper.local_table.c
            or "workspace_id" in mapper.local_table.c
            or not mapper.local_table.name.startswith("agent_")
            and any(
                field in mapper.local_table.c
                for field in (
                    "episode_id",
                    "group_id",
                    "shot_id",
                    "asset_id",
                    "assembly_id",
                    "task_id",
                    "record_id",
                    "script_id",
                    "batch_id",
                )
            )
        )
    )
