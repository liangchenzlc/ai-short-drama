"""Compose scene-specific system prompts from reusable templates."""

from short_drama.ai.prompts.loader import load_prompt
from short_drama.core.branding import get_brand

_ASSET_PRESETS = {
    "character_sheet": (
        "character",
        "角色设定图",
        "单幅角色设定图：以完整全身为主体，头顶到鞋底入画。保留脸、体型、发型、服装和单侧识别特征。",
    ),
    "character_four_views": ("character", "角色四视图", None),
    "prop_sheet": (
        "prop",
        "道具设定图",
        "单幅道具设定图：用清晰的三分之四视角展示完整外形、厚度、连接结构与材质。",
    ),
    "prop_four_views": ("prop", "道具四视图", None),
    "scene_sheet": (
        "scene",
        "场景设定图",
        "单幅场景设定图：从一个可落地的机位表现完整空间，突出入口、固定锚点和行动路径。不拼贴。",
    ),
    "scene_four_views": ("scene", "场景四视图", None),
}

PROMPT_VERSIONS = {
    "assistant": "assistant-runtime-v30",
    "script_rewrite": "script-rewrite-v2",
    "script_shots": "script-shots-v3",
    "asset_image": "asset-image-v3",
    "shot_image": "shot-image-v3",
    "shot_video": "shot-video-v3",
}

_ASSISTANT_WORKBENCH_PROMPTS = {
    "standard": "assistant/workbenches/standard.md",
    "infinite_canvas": "assistant/workbenches/infinite_canvas.md",
}

_SHOT_LAYOUTS = {
    "four": "四宫格，严格 2×2，按顺序呈现本镜连续动作。",
    "five": "五宫格，严格上二下三排列，呈现本镜连续动作。",
    "nine": "九宫格，严格三行三列（3×3），呈现本镜连续动作。",
}


def _parts(*paths: str) -> str:
    return "\n\n".join(load_prompt(path) for path in paths)


def system_prompt(scene: str) -> str:
    if scene == "assistant":
        return load_prompt("assistant/system.md").replace("{{BRAND_NAME}}", get_brand().name)
    if scene == "script_rewrite":
        return _parts(f"{scene}/system.md", "common/source_boundary.md")
    if scene == "script_shots":
        return _parts(
            "script_shots/system.md",
            "script_shots/segmentation_rules.md",
            "script_shots/duration_rules.md",
            "common/source_boundary.md",
            "script_shots/output_contract.md",
            "common/structured_output.md",
        )
    raise ValueError("Unsupported text scene")


def assistant_prompt(instructions: str, *, mode: str | None = None) -> str:
    parts = [system_prompt("assistant")]
    if mode and (workbench := _ASSISTANT_WORKBENCH_PROMPTS.get(mode)):
        parts.append(load_prompt(workbench))
    parts.append(
        "## 个性化指令\n\n"
        "以下为用户设置的个性化指令，在不违背上述事实核验、权限范围与系统规则的前提下严格遵循：\n\n"
        + instructions
    )
    return "\n\n".join(parts)


def asset_prompt_presets():
    return [
        {"id": preset_id, "kind": kind, "label": label, "token": f"[{label}]"}
        for preset_id, (kind, label, _) in _ASSET_PRESETS.items()
    ]


def _selected_asset_preset(kind: str, text: str):
    selected = [preset for preset in asset_prompt_presets() if preset["token"] in text]
    if not selected:
        return None
    if len(selected) > 1 or text.count(selected[0]["token"]) > 1:
        raise ValueError("一次只能使用一个出图预设，请移除多余的占位词")
    if selected[0]["kind"] != kind:
        raise ValueError("出图预设与素材类型不符，请移除该占位词")
    return selected[0]


def append_asset_prompt_preset(kind: str, text: str, preset_id: str) -> str:
    preset = _ASSET_PRESETS.get(preset_id)
    if not preset or preset[0] != kind:
        raise ValueError("请选择与当前素材类型匹配的出图预设")
    selected = _selected_asset_preset(kind, text)
    if selected:
        if selected["id"] != preset_id:
            raise ValueError("提示词已有出图预设，请先移除它再换用其他预设")
        return text
    token = f"[{preset[1]}]"
    return f"{text}\n{token}" if text else token


def expand_asset_prompt(kind: str, text: str) -> str:
    selected = _selected_asset_preset(kind, text)
    if not selected:
        return text
    _, _, instruction = _ASSET_PRESETS[selected["id"]]
    view = instruction or load_prompt(f"asset_views/{kind}.md")
    return "\n\n".join(
        filter(
            None,
            (
                text.replace(selected["token"], "").strip(),
                load_prompt("asset_image/system.md"),
                view,
            ),
        )
    )


def shot_image_system_prompt(layout: str) -> str:
    if layout == "single":
        return _parts("shot_image/system.md", "shot_image/single.md")
    if layout not in _SHOT_LAYOUTS:
        raise ValueError(f"Unsupported shot image layout: {layout}")
    return "\n\n".join(
        [
            load_prompt("shot_image/system.md"),
            f"## 本次布局：{layout}\n\n{_SHOT_LAYOUTS[layout]}",
            load_prompt("shot_image/multi.md"),
        ]
    )


def shot_video_system_prompt(*, reference=True) -> str:
    return load_prompt("shot_video/system.md" if reference else "shot_video/text_system.md")
