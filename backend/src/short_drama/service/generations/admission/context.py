"""Build immutable model input from validated, saved business objects."""

import hashlib
import json

from sqlalchemy import select

from short_drama.ai.business_prompts import text_messages
from short_drama.ai.prompts.registry import PROMPT_VERSIONS, expand_asset_prompt
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.creation.subjects.subject import SubjectDAO
from short_drama.domain import Asset, MediaAsset, Project, ShotAsset, ShotScript


def content_hash(content):
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def asset_snapshot(asset):
    from short_drama.service.creation.assets.images.image_context import asset_image_content

    return {
        "id": str(asset.id),
        **asset_image_content(asset),
        "media_id": str(asset.media_id) if asset.media_id else None,
    }


class GenerationContextService:
    def __init__(self, session, settings=None):
        self.session = session
        self.settings = settings

    def validate_dependencies(self, request):
        """Validate frozen domain dependencies; later private Draft edits are irrelevant."""
        from short_drama.domain import ShotImage
        from short_drama.service.creation.assets.images.image_context import (
            asset_image_stale_reason,
        )
        from short_drama.service.creation.storyboard.videos.video_context import (
            video_source_changed,
        )
        from short_drama.service.generations.admission.project_scope import (
            require_generation_source,
        )

        resolved = require_generation_source(self.session, request.get("source") or {})
        if resolved is None:
            return
        project, target = resolved
        source, snapshot = request["source"], request.get("source_snapshot") or {}
        if str(target.row_version) != str(snapshot.get("source_row_version")):
            raise WorkflowError("generation_source_changed", "生成来源已变化，请重新预检", 409)
        scene = source["scene"]
        changed = False
        if scene == "script_shots":
            assets = self.session.scalars(
                select(Asset)
                .where(Asset.workspace_id == target.workspace_id, Asset.deleted_at.is_(None))
                .order_by(Asset.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            changed = content_hash(target.script) != snapshot.get("content_hash") or [
                asset_snapshot(asset) for asset in assets
            ] != snapshot.get("assets")
        elif scene == "asset_image":
            changed = asset_image_stale_reason(target, request) is not None
        elif scene in {"dialogue_audio", "dialogue_extract"}:
            from short_drama.domain import ProjectAssembly

            assembly = (
                target
                if scene == "dialogue_extract"
                else self.session.get(ProjectAssembly, target.assembly_id)
            )
            changed = snapshot.get("assembly_id") != str(assembly.id)
            if scene == "dialogue_audio":
                from short_drama.service.creation.sound.tracks.snapshot import line_hash

                line = next(
                    (
                        line
                        for line in target.document["dialogue"]
                        if line["id"] == source["line_id"]
                    ),
                    None,
                )
                changed = changed or line is None or line_hash(line) != snapshot.get("line_hash")
        elif scene in {"shot_image", "shot_video"}:
            _project, shot, _assets, _current, digest = self.locked_shot_context(target.id)
            if scene == "shot_image" and snapshot.get("context_hash"):
                changed = digest != snapshot["context_hash"]
            elif scene == "shot_video":
                image = self.session.scalar(select(ShotImage).where(ShotImage.shot_id == shot.id))
                changed = video_source_changed(
                    self.session, snapshot, digest, shot, image, project.id
                )
        if changed:
            raise WorkflowError("generation_source_changed", "生成依赖已变化，请重新预检", 409)

    def prepare_text(self, request):
        from short_drama.service.creation.writing.rewrite.generation import (
            WRITING_SCENES,
            WritingGenerationService,
        )
        from short_drama.service.generations.admission.project_scope import (
            require_generation_source,
        )

        source = request["source"]
        if source["scene"] in WRITING_SCENES:
            return WritingGenerationService(self.session).prepare(request)
        creation, episode = require_generation_source(self.session, source)
        if episode.row_version != int(source["row_version"]):
            raise WorkflowError("writing_version_conflict", "正文已变化，请刷新后生成", 409)
        if not episode.script.strip():
            raise WorkflowError("script_empty", "请先保存分集剧本正文", 422)
        assets = self.session.scalars(
            select(Asset)
            .where(Asset.workspace_id == episode.workspace_id, Asset.deleted_at.is_(None))
            .order_by(Asset.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        snapshot = {
            "project_id": str(creation.id),
            "workspace_id": str(episode.workspace_id),
            "episode_id": str(episode.id),
            "source_row_version": str(episode.row_version),
            "content": episode.script,
            "content_hash": content_hash(episode.script),
            "assets": [asset_snapshot(asset) for asset in assets],
            "storyboard": request["storyboard"],
        }
        source["source_id"] = str(episode.id)
        instructions = request.pop("instructions", "")
        request["source_snapshot"] = snapshot
        request["business_intent"] = {"instructions": instructions}
        request["template_version"] = PROMPT_VERSIONS[source["scene"]]
        request["input"] = {"messages": text_messages(source["scene"], snapshot, instructions)}
        return request

    def prepare_asset_image(self, request):
        from short_drama.service.creation.assets.images.image_context import (
            asset_image_content,
            asset_image_content_hash,
            asset_reference_notes,
            creative_name,
            image_subject_content,
            validate_image_mentions,
        )

        source = request["source"]
        asset = self.session.scalar(
            select(Asset)
            .where(Asset.id == int(source["asset_id"]))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if asset is None:
            raise NotFound("Asset does not exist")
        if asset.row_version != int(source["row_version"]):
            raise WorkflowError(
                "asset_version_conflict", "Asset changed; refresh before generating"
            )
        if str(asset.project_id) != str(source.get("project_id")) or asset.deleted_at is not None:
            raise WorkflowError("source_mismatch", "素材不属于当前作品", 422)
        content = asset_image_content(asset)
        supplement = request["input"].get("prompt", "")
        visual_content = {
            key: value
            for key, value in {
                "name": creative_name(content["name"]),
                "subject": image_subject_content(content["subject"]),
            }.items()
            if value
        }
        references = request["input"].get("reference_media_ids", [])
        if not supplement.strip() and not visual_content and not references:
            raise WorkflowError(
                "image_content_required", "请填写画面要求、主体内容或添加参考图片", 422
            )
        request["source_snapshot"] = {
            "asset": content,
            "project_id": str(asset.project_id),
            "workspace_id": str(asset.workspace_id),
            "source_row_version": str(asset.row_version),
            "asset_content_hash": asset_image_content_hash(content),
            "template_version": PROMPT_VERSIONS["asset_image"],
            "instructions": supplement,
        }
        if request.get("creation_draft_snapshot"):
            request["source_snapshot"]["creation_draft"] = request["creation_draft_snapshot"]
        validate_image_mentions(supplement, len(references))
        try:
            expanded_prompt = expand_asset_prompt(asset.kind, supplement)
        except ValueError as error:
            raise WorkflowError("invalid_asset_prompt_preset", str(error), 422) from error
        prompt = "\n".join(
            filter(
                None,
                [
                    expanded_prompt,
                    *asset_reference_notes(
                        self.session,
                        asset.project_id,
                        asset.workspace_id,
                        references,
                        subject_id=asset.subject_id,
                    ),
                    "素材资料：" + json.dumps(visual_content, ensure_ascii=False)
                    if visual_content
                    else "",
                ],
            )
        )
        request["input"] = {
            "prompt": prompt or "根据参考图片生成",
            "reference_media_ids": references,
        }
        return request

    def locked_shot_context(self, shot_id):
        from short_drama.service.creation.storyboard.management.context import (
            compute_shot_context_hash,
            normalize_shot_context,
        )

        project_id = self.session.scalar(
            select(ShotScript.project_id).where(ShotScript.id == int(shot_id))
        )
        if project_id is None:
            raise NotFound("分镜不存在")
        creation = self.session.scalar(
            select(Project)
            .where(Project.id == project_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        shot = self.session.scalar(
            select(ShotScript)
            .where(ShotScript.id == int(shot_id))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if creation is None or shot is None:
            raise NotFound("分镜不存在")
        if shot.deleted_at is not None:
            raise WorkflowError("shot_archived", "此分镜已归档")
        assets = list(
            self.session.scalars(
                select(Asset)
                .join(ShotAsset, ShotAsset.asset_id == Asset.id)
                .where(ShotAsset.shot_id == shot.id)
                .order_by(Asset.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        subjects = SubjectDAO(self.session)
        for workspace_id, subject_id in sorted(
            {
                (asset.workspace_id, asset.subject_id)
                for asset in assets
                if asset.subject_id is not None
            }
        ):
            subjects.for_workspace(workspace_id, subject_id, for_update=True)
        values = {
            "shot_id": shot.id,
            "workspace_id": shot.workspace_id,
            "episode_id": shot.episode_id,
            "script": shot.script,
            "title": shot.title,
            "shot_size": shot.shot_size,
            "details": shot.details,
            "duration_ms": shot.duration_ms,
            "assets": assets,
        }
        return (
            creation,
            shot,
            assets,
            normalize_shot_context(**values),
            compute_shot_context_hash(**values),
        )

    def prepare_shot_image(self, request, *, include_saved_references=True):
        from short_drama.service.creation.assets.images.image_context import (
            asset_reference_notes,
            creative_name,
            image_subject_content,
            validate_image_mentions,
        )

        source = request["source"]
        creation, shot, assets, snapshot, digest = self.locked_shot_context(source["shot_id"])
        if shot.row_version != int(source["row_version"]) or source["context_hash"] != digest:
            raise WorkflowError("shot_version_conflict", "分镜内容已变化，请刷新后生成")
        private_draft = request.get("creation_draft_snapshot")
        if private_draft:
            personal = private_draft.get("image_settings") or {}
            if source["layout"] != personal.get("layout", "single"):
                raise WorkflowError("generation_settings_changed", "Saved image layout changed")
        references = []
        if include_saved_references and not private_draft:
            references = [str(a.media_id) for a in assets if a.media_id is not None]
        extra = request["input"].get("reference_media_ids", [])
        for identifier in [] if private_draft or not include_saved_references else extra:
            if str(identifier) not in references and not self.session.scalar(
                select(MediaAsset.id).where(
                    MediaAsset.media_id == int(identifier), MediaAsset.media_type == "image"
                )
            ):
                raise WorkflowError(
                    "invalid_reference_media", "额外参考图必须来自生成资产库或素材当前图片", 422
                )
        references = (
            list(dict.fromkeys([*references, *map(str, extra)]))
            if include_saved_references
            else list(map(str, extra))
        )
        if len(references) > 16:
            raise WorkflowError("reference_limit_exceeded", "参考图片不能超过16张", 422)
        supplement = request["input"].get("prompt", "").strip()
        if not supplement and not references:
            raise WorkflowError("image_content_required", "请填写分镜图画面要求或添加参考图片", 422)
        source.update(
            project_id=str(creation.id),
            source_id=str(shot.id),
            workspace_id=str(shot.workspace_id),
            episode_id=str(shot.episode_id),
        )
        request["source_snapshot"] = {
            **snapshot,
            "context_hash": digest,
            "project_id": str(shot.project_id),
            "workspace_id": str(shot.workspace_id),
            "episode_id": str(shot.episode_id),
            "source_row_version": str(shot.row_version),
        }
        if private_draft:
            request["source_snapshot"]["creation_draft"] = private_draft
        request["business_intent"] = {"instructions": supplement}
        request["template_version"] = PROMPT_VERSIONS["shot_image"]
        visual_details = {
            key: snapshot["shot"][key]
            for key in ("title", "shot_size")
            if snapshot["shot"].get(key)
        }
        visual_details.pop("title", None)
        title = creative_name(snapshot["shot"].get("title", ""))
        if title:
            visual_details["title"] = title
        visual_details.update(
            {
                key: value
                for key, value in (snapshot["shot"].get("details") or {}).items()
                if key in {"camera_angle", "camera_movement"} and value
            }
        )
        validate_image_mentions(supplement, len(references))
        prompt_parts = [supplement or "根据参考图片生成"]
        notes = asset_reference_notes(self.session, shot.project_id, shot.workspace_id, references)
        prompt_parts.extend(notes)
        if notes and source["layout"] == "single":
            prompt_parts.append(
                "输出单幅分镜画面。素材图只用于角色、道具和场景一致性，不复制设定板布局。"
            )
        if visual_details:
            prompt_parts.append("镜头资料：" + json.dumps(visual_details, ensure_ascii=False))
        subjects = [image_subject_content(asset["subject"]) for asset in snapshot["assets"]]
        for subject in subjects:
            if subject:
                prompt_parts.append(f"主体资料：{json.dumps(subject, ensure_ascii=False)}")
        request["input"] = {
            "prompt": "\n".join(prompt_parts),
            "reference_media_ids": references,
        }
        return request

    def prepare_shot_video(self, request, *, frozen_tool_input=False):
        from short_drama.ai.business_prompts import video_prompt_parts
        from short_drama.domain import ShotImage, ShotVideo
        from short_drama.service.creation.assets.images.image_context import (
            asset_reference_notes,
            validate_image_mentions,
        )
        from short_drama.service.creation.sound.voices.context import native_context, native_prompt
        from short_drama.service.creation.storyboard.videos.video_context import (
            video_context_hash,
        )

        source = request["source"]
        creation, shot, _assets, snapshot, image_hash = self.locked_shot_context(source["shot_id"])
        image = self.session.scalar(
            select(ShotImage).where(ShotImage.shot_id == shot.id).with_for_update()
        )
        private_draft = request.get("creation_draft_snapshot")
        if not private_draft and not frozen_tool_input:
            raise WorkflowError("generation_settings_required", "请先保存分镜视频生成设置", 422)
        prompt = private_draft["input_text"].strip() if private_draft else ""
        if private_draft and not prompt:
            raise WorkflowError("video_content_required", "请填写分镜视频提示词", 422)
        selection = private_draft["video_references"] if private_draft else None
        requested_reference = source.get("reference_media_id")
        reference_id = requested_reference if selection is None else None
        if requested_reference is not None and image is None:
            raise WorkflowError("video_reference_required", "请先采用一张分镜参考图", 422)
        digest = video_context_hash(
            image_hash,
            image.media_id if image else None,
            session=self.session,
            shot=shot,
        )
        if (
            shot.row_version != int(source["row_version"])
            or source["context_hash"] != digest
            or requested_reference is not None
            and int(requested_reference) != image.media_id
        ):
            raise WorkflowError("shot_version_conflict", "分镜、提示词或参考图已变化，请刷新后生成")
        personal = (private_draft or {}).get("video_settings") or {}
        duration = personal.get("duration_ms") or shot.duration_ms
        requested_duration = request["parameters"].get("duration_ms")
        if requested_duration is not None and requested_duration != duration:
            raise WorkflowError("generation_settings_changed", "请保存视频时长后重新生成", 409)
        expected = {
            "duration_ms": duration,
            "resolution": personal.get("resolution")
            or request["parameters"].get("resolution")
            or "720p",
        }
        references = [str(reference_id)] if reference_id is not None else []
        reference_assets = []
        if selection is not None:
            for item in selection:
                if item["type"] == "asset":
                    asset = self.session.scalar(
                        select(Asset)
                        .where(Asset.id == int(item["asset_id"]))
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                    if asset is None or asset.media_id is None:
                        raise WorkflowError("video_reference_missing", "视频参考素材尚无图片", 422)
                    references.append(str(asset.media_id))
                    reference_assets.append(
                        {"asset_id": str(asset.id), "media_id": str(asset.media_id)}
                    )
                else:
                    reference_id = item["media_id"]
                    references.append(str(reference_id))
            references = list(dict.fromkeys(references))
            if len(references) > 9:
                raise WorkflowError("reference_limit_exceeded", "视频参考图片不能超过9张", 422)
        source["reference_media_id"] = str(reference_id) if reference_id is not None else None
        snapshot = {**snapshot, "video_duration_ms": duration}
        native = native_context(self.session, shot, strict=True, settings=self.settings)
        prompt_snapshot = {
            **snapshot,
            "native_speech": native,
            "input_mode": "omni_reference" if references else "text_to_video",
            "has_shot_reference": reference_id is not None,
        }
        effective_aspect = personal.get("aspect", request["parameters"].get("aspect"))
        validate_image_mentions(prompt, len(references))
        visual_references = asset_reference_notes(
            self.session, shot.project_id, shot.workspace_id, references
        )
        parts = video_prompt_parts(
            {**prompt_snapshot, "output": {"aspect": effective_aspect}},
            "\n".join([prompt, *visual_references]),
        )
        source.update(
            project_id=str(creation.id),
            source_id=str(shot.id),
            workspace_id=str(shot.workspace_id),
            episode_id=str(shot.episode_id),
        )
        current_video = self.session.scalar(
            select(ShotVideo)
            .where(ShotVideo.shot_id == shot.id, ShotVideo.active_slot == 1)
            .with_for_update()
        )
        request["source_snapshot"] = {
            **snapshot,
            "context_hash": digest,
            "generation_context_hash": video_context_hash(
                image_hash,
                reference_id,
                session=self.session,
                shot=shot,
            ),
            "reference_tracks_primary": requested_reference is not None
            and str(reference_id) == str(requested_reference),
            "confirmed_video_media_id": str(current_video.media_id) if current_video else None,
            "shot_context_hash": image_hash,
            "reference_media_id": str(reference_id) if reference_id is not None else None,
            "reference_media_ids": references,
            "video_reference_assets": reference_assets,
            "reference_layout": (
                image.layout if image and str(image.media_id) == str(reference_id) else None
            ),
            "input_mode": prompt_snapshot["input_mode"],
            "project_id": str(shot.project_id),
            "workspace_id": str(shot.workspace_id),
            "episode_id": str(shot.episode_id),
            "source_row_version": str(shot.row_version),
            "video_prompt": prompt,
            "video_settings": expected,
            "system_prompt": parts["system"],
            "user_prompt": parts["user"],
        }
        if private_draft:
            request["source_snapshot"]["creation_draft"] = private_draft
        request["template_version"] = PROMPT_VERSIONS["shot_video"]
        request["parameters"] = {**expected, "aspect": effective_aspect}
        request["input"] = {
            "prompt": parts["prompt"],
            "reference_media_ids": references,
        }
        if native is not None:
            request["source_snapshot"]["native_speech"] = native
            request["input"]["audio_reference_media_ids"] = [
                v["media_id"] for v in native["voices"]
            ]
            request["input"]["prompt"] += native_prompt(native)
            request["parameters"]["generate_audio"] = True
        return request
