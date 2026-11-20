"""Model-specific Seedance limits and Ark's shared video request contract."""

from short_drama.ai.adapters.video.config import ARK_VIDEO, is_seedance_2, is_seedance_25
from short_drama.ai.gateway.endpoints import endpoint
from short_drama.ai.types import GenerationError

ARK_VIDEO_TASKS = "/contents/generations/tasks"


def ark_video_capability(model: str) -> dict:
    modern, series25 = is_seedance_2(model), is_seedance_25(model)
    limited = any(f"-{speed}" in model for speed in ("fast", "mini", "flash"))
    limit = 30 if series25 else 15 if modern else 12
    images, multimodal = (
        (10, 5)
        if series25 and limited
        else (30, 10)
        if series25
        else (9, 3)
        if modern
        else (1 if "pro-fast" in model else 2, 0)
    )
    resolutions = ["480p", "720p"]
    if not modern or not limited:
        resolutions.append("1080p")
        if modern:
            resolutions.append("4k")
    operations = ["text_to_video", "image_to_video"]
    if modern:
        operations.append("reference_to_video")
    if series25:
        operations.extend(["audio_to_video", "extend", "replace_element", "inpaint"])
    return {
        "references": {
            "maxImages": images,
            "maxVideos": multimodal,
            "maxAudios": multimodal,
            "maxImageBytes": 30 * 1024**2,
            "maxAudioBytes": 15 * 1024**2,
            "maxVideoBytes": 200 * 1024**2,
            "maxVideoDurationSeconds": limit,
            "minVideoDurationSeconds": 2 if modern else 0,
            "minAudioDurationSeconds": 2 if modern else 0,
            "maxAudioDurationSeconds": limit,
            "maxVideoTotalDurationSeconds": limit,
            "maxAudioTotalDurationSeconds": limit,
            "promptMaxChars": 8000,
        },
        "duration": {
            "selection": "enum",
            "values": ([-1] if modern else []) + list(range(4 if modern else 2, limit + 1)),
            "default": -1 if series25 else 5,
        },
        "ratios": ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "adaptive", "auto"],
        "defaultRatio": "adaptive" if modern else "16:9",
        "resolutions": resolutions,
        "defaultResolution": "720p" if modern else "1080p",
        "generateAudio": {"supported": modern, "default": modern},
        "watermark": {"supported": True, "default": False},
        "operations": operations,
        "defaultOperation": "text_to_video",
    }


def ark_draft_final_resolutions(model: str) -> list[str]:
    if not is_seedance_25(model):
        return []
    return [
        value for value in ark_video_capability(model)["resolutions"] if value in {"1080p", "4k"}
    ]


def ark_video_item(kind, role, url):
    field = f"{kind}_url"
    return {"type": field, field: {"url": url}, "role": role}


def build_ark_video(snapshot, prompt, media, parameters, *, operation=None):
    model = snapshot["model_key"]
    profile = ark_video_capability(model)
    modern, series25 = profile["generateAudio"]["supported"], is_seedance_25(model)
    roles = [item["role"] for item in media]
    first, last = roles.count("first_frame"), roles.count("last_frame")
    images, videos, audios = (
        roles.count(f"reference_{name}") for name in ("image", "video", "audio")
    )
    duration = parameters.get("duration")
    ratio = parameters.get("ratio")
    resolution = parameters.get("resolution")
    if resolution:
        resolution = {
            "2160p": "4k",
            "2160": "4k",
            "480": "480p",
            "720": "720p",
            "1080": "1080p",
        }.get(resolution.lower(), resolution.lower())
    refs = profile["references"]
    if (
        (duration is not None and duration not in profile["duration"]["values"])
        or (resolution and resolution not in profile["resolutions"])
        or (ratio and ratio not in profile["ratios"])
        or first > 1
        or last > 1
        or (last and (not first or "pro-fast" in model))
        or (operation == "text_to_video" and media)
        or (operation == "image_to_video" and not first)
        or (operation not in {None, "text_to_video", "image_to_video"} and not media)
        or (first and (images or videos or audios or first + last != len(media)))
        or images > (refs["maxImages"] if modern else 0)
        or videos > refs["maxVideos"]
        or audios > refs["maxAudios"]
        or (audios and not (series25 or images or videos))
    ):
        raise GenerationError("unsupported_parameters")
    body = {"model": model, "content": [{"type": "text", "text": prompt}, *media]}
    if parameters.get("draft"):
        if not ark_draft_final_resolutions(model):
            raise GenerationError("unsupported_parameters")
        body["draft"] = True
        resolution = "480p"
    if parameters.get("return_last_frame"):
        if not modern:
            raise GenerationError("unsupported_parameters")
        body["return_last_frame"] = True
    if series25 and (images or audios or videos):
        body["omni_reference_task_type"] = {
            "extend": "extend",
            "replace_element": "edit",
            "inpaint": "edit",
        }.get(operation, "reference")
        task_type = body["omni_reference_task_type"]
        if task_type in {"edit", "extend"} and not videos:
            raise GenerationError("unsupported_video_operation")
        if task_type in {"edit", "extend"}:
            ratio = "adaptive"
        if task_type == "edit":
            duration = -1
    if (series25 and first) or ratio == "auto":
        ratio = "adaptive"
    if ratio == "adaptive" and not (modern or first):
        ratio = None
    if ratio:
        body["ratio"] = ratio
    if resolution:
        body["resolution"] = resolution
    if duration is not None:
        body["duration"] = duration
    audio = parameters.get("generate_audio")
    if audio is not None:
        if type(audio) is not bool or audio and not modern:
            raise GenerationError("native_audio_unsupported")
        if modern:
            body["generate_audio"] = audio
    if "watermark" in parameters:
        body["watermark"] = parameters["watermark"]
    return endpoint(snapshot["base_url"], ARK_VIDEO_TASKS, ARK_VIDEO), {}, body


def build_ark_draft_final(
    snapshot: dict, draft_task_id: str, resolution: str, *, return_last_frame=False
):
    model = snapshot["model_key"]
    if resolution not in ark_draft_final_resolutions(model):
        raise GenerationError("unsupported_parameters")
    return (
        endpoint(snapshot["base_url"], ARK_VIDEO_TASKS, ARK_VIDEO),
        {},
        {
            "model": model,
            "content": [{"type": "draft_task", "draft_task": {"id": draft_task_id}}],
            "resolution": resolution,
            **({"return_last_frame": True} if return_last_frame else {}),
        },
    )
