"""Saved shot video admission and atomic adoption for private assistant media intents."""

from copy import deepcopy
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from short_drama.core.config import Settings
from short_drama.core.exceptions import BusinessError, Conflict, NotFound, WorkflowError
from short_drama.domain import (
    AIModelConfig,
    Asset,
    AsyncTask,
    MediaAsset,
    Project,
    ShotScript,
)
from short_drama.domain.assistant.operations.media import AgentMediaRequest
from short_drama.schemas.assistant.operations.media import AssistantShotVideoRequest
from short_drama.service.creation.sound.voices.context import native_context, native_prompt
from short_drama.service.creation.storyboard.videos.video_admission import _current, _video_state
from short_drama.service.creation.storyboard.videos.video_admission import (
    shot_video_may_submit as shot_video_may_submit,
)
from short_drama.service.creation.storyboard.videos.video_context import DEFAULT_VIDEO_SETTINGS
from short_drama.service.identity.authentication.actor import business_actor_locked
from short_drama.service.media.image_tools.adoption import media_target_identity
from short_drama.service.media.library.assets import MediaAssetService


def _native_source(
    session: Session,
    shot: ShotScript,
    values: AssistantShotVideoRequest,
    trusted: dict[str, Any],
    settings: Settings,
) -> dict[str, Any]:
    if not (settings.native_video_enabled and settings.audio_production_enabled):
        raise WorkflowError("assistant_native_video_disabled", "原生有声视频功能尚未启用", 409)
    current = native_context(session, shot, strict=True, settings=settings)
    if current is None:
        raise Conflict("作品未使用原生有声模式，请先明确保存声音模式")
    dialogue = trusted["dialogue"]
    if (
        str(values.native_dialogue_version) != dialogue["row_version"]
        or str(current["dialogue_version"]) != dialogue["row_version"]
        or {"reviewed": current["reviewed"], "lines": current["lines"]} != dialogue["document"]
    ):
        raise Conflict("分镜对白在选入后已变化，请核对并主动刷新引用")
    supplied = {
        str(voice.character_id): {
            "row_version": str(voice.row_version),
            "voice_version": str(voice.voice_version),
        }
        for voice in values.native_voice_versions
    }
    expected = {
        identifier: {
            "row_version": source["row_version"],
            "voice_version": source["voice_binding"]["row_version"],
        }
        for identifier, source in trusted["voices"].items()
    }
    if supplied != expected or {voice["character_id"] for voice in current["voices"]} != set(
        expected
    ):
        raise Conflict("说话角色或音色版本超出可信来源，请核对角色引用")
    for voice in current["voices"]:
        source = trusted["voices"][voice["character_id"]]
        character = session.scalar(
            select(Asset)
            .where(Asset.id == int(voice["character_id"]), Asset.project_id == shot.project_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        binding = {
            "row_version": str(voice["version"]),
            "record_id": voice["record_id"],
            "media_id": voice["media_id"],
        }
        if (
            character is None
            or str(character.row_version) != source["row_version"]
            or binding != source["voice_binding"]
        ):
            raise Conflict("角色或音色在选入后已变化，请核对并主动刷新引用")
    return current


def prepare_shot_video_locked(
    session: Session,
    owner: int,
    project_id: str,
    values: AssistantShotVideoRequest,
    trusted_version: int,
    *,
    trusted_native: dict[str, Any] | None = None,
    settings: Settings | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    project, shot, image, context, native = _current(
        session, owner, project_id, str(values.target_id), settings=settings
    )
    if values.row_version != trusted_version or shot.row_version != trusted_version:
        raise Conflict("分镜在选入后已变化，请核对并主动刷新引用")
    from short_drama.service.creation.assets.images.image_context import validate_image_mentions

    validate_image_mentions(values.prompt, len(values.reference_media_ids))
    selected_image = image if image and image.media_id in values.reference_media_ids else None
    if trusted_native is not None:
        native = _native_source(session, shot, values, trusted_native, settings or Settings())
    elif native is not None or values.native_dialogue_version is not None:
        raise WorkflowError(
            "assistant_native_video_scope", "原生有声视频需先明确核对对白与音色来源", 409
        )
    model = session.scalar(
        select(AIModelConfig)
        .where(AIModelConfig.id == values.model_config_id, AIModelConfig.owner_user_id == owner)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if model is None or model.service_type != "video" or not model.enabled or model.is_deleted:
        raise WorkflowError("assistant_model_unavailable", "本人视频模型已停用或不可用", 409)
    if model.row_version != values.model_version:
        raise Conflict("视频模型配置已变化，请重新核对")
    saved = DEFAULT_VIDEO_SETTINGS
    before = _video_state(session, shot)
    return {
        "project_id": str(project.id),
        "config_id": str(model.id),
        "source": {
            "scene": "shot_video",
            "project_id": str(project.id),
            "workspace_id": str(shot.workspace_id),
            "episode_id": str(shot.episode_id),
            "shot_id": str(shot.id),
            "row_version": str(shot.row_version),
            "context_hash": context,
            "reference_media_id": str(selected_image.media_id) if selected_image else None,
        },
        "parameters": {
            "duration_ms": saved.get("duration_ms") or shot.duration_ms,
            "resolution": saved["resolution"],
        },
    }, {
        "project_id": str(project.id),
        **media_target_identity(shot, "shot"),
        "kind": "shot",
        "id": str(shot.id),
        "name": shot.title or f"分镜 {shot.position} 视频",
        "row_version": str(shot.row_version),
        "before": before,
        "context_hash": context,
        "reference_media_id": str(selected_image.media_id) if selected_image else None,
        "reference_layout": selected_image.layout if selected_image else None,
        **(
            {"native_speech": native, "native_sources": deepcopy(trusted_native)}
            if trusted_native is not None
            else {}
        ),
        "provider_input": {
            "prompt": values.prompt + (native_prompt(native) if trusted_native is not None else ""),
            "reference_media_ids": list(values.reference_media_ids),
            **(
                {"audio_reference_media_ids": [voice["media_id"] for voice in native["voices"]]}
                if trusted_native is not None
                else {}
            ),
        },
    }


def settle_shot_video_locked(
    session: Session,
    owner: int,
    intent: AgentMediaRequest,
    native: AsyncTask,
    outputs: list[MediaAsset],
    *,
    settings: Settings | None = None,
) -> tuple[dict[str, Any], str, dict[str, str] | None]:
    target = intent.frozen_target
    available = (
        session.scalar(
            select(ShotScript.id)
            .join(Project, Project.id == ShotScript.project_id)
            .where(
                ShotScript.id == int(target["id"]),
                ShotScript.project_id == int(target["project_id"]),
                ShotScript.deleted_at.is_(None),
                Project.owner_user_id == owner,
                Project.archived_at.is_(None),
                Project.workspace_mode == "standard",
            )
        )
        is not None
    )
    result = {
        "adopted": False,
        "target_version": target["row_version"],
        "target_available": available,
        "items": [
            {
                "id": str(output.id),
                "media_id": str(output.media_id),
                "output_index": output.output_index,
                "status": "ready",
            }
            for output in outputs
        ],
    }
    if native.status != "succeeded" or len(outputs) != 1:
        return (
            result,
            "failed",
            {
                "code": "assistant_media_partial_failure",
                "message": "视频未全部生成成功，已保存产物保留在私人任务和素材中",
            },
        )
    if not available or not shot_video_may_submit(session, owner, intent, settings=settings):
        return (
            result,
            "conflict",
            {
                "code": "assistant_media_adoption_conflict",
                "message": "分镜、参考图或当前视频已变化，产物已保留",
            },
        )
    original = {
        key: session.info[key] for key in ("actor", "resource_scope") if key in session.info
    }
    actor = session.info.get("actor")
    if actor is not None and actor.user_id != owner:
        raise NotFound("视频采用账号不匹配")
    session.info["actor"] = actor or business_actor_locked(
        session, user_id=owner, request_id=f"assistant-media:{intent.operation_id}"
    )
    try:
        try:
            with session.begin_nested():
                receipt = MediaAssetService(session, None, None).apply_locked(
                    outputs[0].id,
                    {
                        "target": {"type": "shot_video", "id": target["id"]},
                        "expected_row_version": target["row_version"],
                        "expected_context_hash": target["context_hash"],
                        "expected_media_id": (target["before"]["video"] or {}).get("media_id"),
                    },
                )
        except BusinessError as error:
            return result, "conflict", {"code": error.code, "message": error.message}
        return (
            {
                **result,
                "adopted": True,
                "target_version": receipt["row_version"],
                "assistant_shot_transition": receipt["assistant_shot_transition"],
                "assistant_adoption_before": receipt["assistant_adoption_before"],
                "assistant_adoption_snapshot": receipt["assistant_adoption_snapshot"],
            },
            "succeeded",
            None,
        )
    finally:
        for key in ("actor", "resource_scope"):
            if key in original:
                session.info[key] = original[key]
            else:
                session.info.pop(key, None)


def shot_video_changes_locked(session: Session, intent: AgentMediaRequest) -> list[dict[str, Any]]:
    if not intent.result or not intent.result.get("adopted"):
        return []
    target = intent.frozen_target
    shot = session.get(ShotScript, int(target["id"]))
    if shot is None or str(shot.row_version) != intent.result["target_version"]:
        return []
    after = _video_state(session, shot)
    if after != intent.result.get("assistant_adoption_snapshot"):
        return []
    return [
        {
            "kind": "shot",
            "id": target["id"],
            "media_role": "video",
            "before": deepcopy(intent.result["assistant_adoption_before"]),
            "after": after,
        }
    ]
