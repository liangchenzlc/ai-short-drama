"""Native invalidation summaries, serialized once with the API's snake_case fields."""

from typing import Literal

from short_drama.schemas.base import Identifier, InputModel
from short_drama.schemas.creation.drafts.drafts import DraftPurpose


def workbench_key(kind: str, identifier, purpose: DraftPurpose | None = None) -> str:
    return f"{kind}:{identifier}:{purpose}" if purpose else f"{kind}:{identifier}"


def workbench_resource_key(resource: dict) -> str:
    kind = resource.get("kind")
    purpose = (
        (resource.get("target") or resource).get("purpose")
        if kind == "generation_settings"
        else None
    )
    return workbench_key(kind, resource.get("id"), purpose)


class WorkbenchSource(InputModel):
    kind: Literal["operation", "request", "generation"]
    id: str
    version: Identifier | None = None


class WorkbenchResourceTarget(InputModel):
    kind: Literal["asset", "shot"]
    id: Identifier
    purpose: DraftPurpose


class WorkbenchResourceChange(InputModel):
    kind: Literal[
        "project_name",
        "workspace_settings",
        "story",
        "episode",
        "subject",
        "asset",
        "shot",
        "generation_settings",
    ]
    id: Identifier
    action: Literal["created", "updated", "deleted", "reordered"]
    row_version: Identifier | None = None
    settings_version: Identifier | None = None
    episode_id: Identifier | None = None
    target: WorkbenchResourceTarget | None = None


class WorkbenchCollectionChange(InputModel):
    kind: Literal["episodes", "subjects", "assets", "shots"]
    episode_id: Identifier | None = None
    version: Identifier | None = None


class WorkbenchGenerationChange(InputModel):
    generation_id: Identifier
    target_kind: Literal["asset", "shot"]
    target_id: Identifier


class WorkbenchChange(InputModel):
    account_id: Identifier
    project_id: Identifier
    workspace_id: Identifier
    episode_id: Identifier | None = None
    source: WorkbenchSource
    resources: list[WorkbenchResourceChange]
    collections: list[WorkbenchCollectionChange]
    generations: list[WorkbenchGenerationChange] | None = None
