from pydantic import TypeAdapter, ValidationError

from short_drama.core.exceptions import WorkflowError
from short_drama.core.skill_catalog import BUILTIN_NAMES
from short_drama.schemas.assistant.context.context import SkillSelection
from short_drama.schemas.canvas.generation.generation_parameters import CanvasAudioParameters
from short_drama.schemas.generations.admission.generation import Prompt
from short_drama.service.skills.catalog.versions import current_version

prompt_adapter = TypeAdapter(Prompt)


def home_skill_instruction(kind, instructions, prompt, config):
    """Apply immutable skill prose at admission; it is never part of the editable prompt."""
    try:
        if kind == "audio":
            value = "\n\n".join(filter(None, (config.get("audioInstructions"), instructions)))
            CanvasAudioParameters(mode="audio", instructions=value)
            return prompt, {**config, "audioInstructions": value}
        value = f"{prompt}\n\n【创作技能】\n{instructions}"
        prompt_adapter.validate_python(value)
        return value, config
    except (TypeError, ValidationError):
        raise WorkflowError(
            "prompt_skill_too_long", "技能与正文超出模型输入长度，请缩短正文或更换技能", 422
        ) from None


def apply_home_skill(session, actor_id, payload, source):
    saved = source.get("metadata", {}).get("homeSkill")
    if not saved:
        return payload
    try:
        skill = SkillSelection.model_validate(saved)
    except ValidationError:
        raise WorkflowError("prompt_skill_unavailable", "节点技能版本无效", 422) from None
    version = current_version(session, skill.id, skill.content_version)
    if version is None or not (
        version.owner_user_id == actor_id
        or version.owner_user_id is None
        and skill.id in BUILTIN_NAMES
    ):
        raise WorkflowError("prompt_skill_unavailable", "节点技能版本已不可用", 422)
    if version.package_metadata.get("required_tools"):
        name = version.package_metadata.get("name") or skill.id
        raise WorkflowError(
            "prompt_skill_requires_agent",
            f"技能「{name}」需要助手工具，请切换 Agent 模式或移除技能",
            422,
        )
    prompt, config = home_skill_instruction(
        payload.input.mode, version.instructions, payload.prompt, payload.input.config
    )
    return payload.model_copy(
        update={
            "prompt": prompt,
            "input": payload.input.model_copy(update={"prompt": prompt, "config": config}),
        }
    )
