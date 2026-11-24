"""Stable facade for versioned, package-backed business prompts."""

import json

from short_drama.ai.prompts import system_prompt


def text_messages(scene, snapshot, instructions=""):
    return [
        {"role": "system", "content": system_prompt(scene)},
        {
            "role": "user",
            "content": json.dumps(
                {"source": snapshot, "additional_requirements": instructions}, ensure_ascii=False
            ),
        },
    ]


def video_prompt_parts(snapshot, user_prompt):
    from short_drama.ai.prompts.registry import shot_video_system_prompt

    parts = [user_prompt]
    shot = snapshot["shot"]
    if shot.get("title"):
        parts.append(f"镜头名称：{shot['title']}")
    if shot.get("shot_size"):
        parts.append(f"景别：{shot['shot_size']}")
    details = snapshot["shot"].get("details") or {}
    for field, label in (
        ("camera_angle", "机位角度"),
        ("camera_movement", "运镜"),
        ("dialogue_note", "对白设想"),
        ("sound", "声音设想"),
    ):
        if details.get(field) and not (field == "dialogue_note" and snapshot.get("native_speech")):
            parts.append(f"{label}：{details[field]}")
    kinds = {"character": "人物", "prop": "道具", "scene": "场景"}
    for asset in snapshot["assets"]:
        label = kinds.get(asset["kind"], "素材")
        # Image-generation prompts contain layout instructions, not motion constraints.
        parts.append(f"{label} {asset['name']}")
        subject = asset["subject"]
        if subject:
            facts = {key: value for key, value in subject.items() if key != "id" and value}
            parts.append(f"{label}资料：{json.dumps(facts, ensure_ascii=False)}")
    aspect = (snapshot.get("output") or {}).get("aspect")
    if aspect:
        parts.append(
            f"视频画幅：{aspect}。"
            if snapshot.get("input_mode") == "text_to_video"
            or snapshot.get("has_shot_reference") is False
            else f"视频画幅：{aspect}，参考图的宫格排版不决定输出画幅。"
        )
    duration = snapshot.get("video_duration_ms", snapshot["shot"]["duration_ms"])
    parts.append(f"本次视频时长：{duration / 1000:g} 秒，按此时长安排动作、运镜与结束停留。")
    has_shot_reference = snapshot.get(
        "has_shot_reference", snapshot.get("input_mode") != "text_to_video"
    )
    system = shot_video_system_prompt(reference=has_shot_reference)
    if snapshot.get("input_mode") == "omni_reference" and not has_shot_reference:
        system += "\n\n使用提供的参考图片保持人物、场景和道具的视觉一致性。"
    user = "\n".join(parts)
    return {"system": system, "user": user, "prompt": f"{system}\n\n{user}"}
