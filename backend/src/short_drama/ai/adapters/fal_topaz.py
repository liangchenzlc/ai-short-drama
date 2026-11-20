"""Canvas-only Topaz models on the official fal queue."""

import re

from short_drama.ai.types import GenerationError, GenerationResult

FAL_QUEUE = "https://queue.fal.run"
FAL_TOPAZ_ADAPTERS = {f"fal_topaz_{kind}.v1": kind for kind in ("image", "video")}
FAL_TOPAZ_MODELS = {
    "topaz/upscale/image/precision": ("image", "Standard V2"),
    "topaz/upscale/image/generative": ("image", "Wonder 3.5"),
    "topaz/upscale/video/precision": ("video", "Proteus"),
    "topaz/upscale/video/generative": ("video", "Starlight Fast 2"),
}


def fal_topaz_model(snapshot: dict) -> str:
    key = snapshot.get("model_key", "")
    model = FAL_TOPAZ_MODELS.get(key)
    if (
        snapshot["base_url"].strip().rstrip("/") != FAL_QUEUE
        or model is None
        or snapshot.get("service_type") != model[0]
    ):
        raise GenerationError("unsupported_protocol")
    return key


def build_fal_topaz(snapshot: dict, request: dict, adapter: str) -> tuple[str, dict, dict]:
    model = fal_topaz_model(snapshot)
    kind = FAL_TOPAZ_ADAPTERS[adapter]
    if not request.get("canvas_upscale") or snapshot["service_type"] != kind:
        raise GenerationError("unsupported_parameters")
    config = request["canvas_request"]["input"]["config"]
    scale = config.get("scale")
    if type(scale) is not int or not 1 <= scale <= 4 or config.keys() - {"scale", "outputFormat"}:
        raise GenerationError("unsupported_parameters")
    body = {"model": FAL_TOPAZ_MODELS[model][1], "upscale_factor": scale}
    if kind == "image":
        output = config.get("outputFormat", "png")
        if output not in {"png", "jpeg"}:
            raise GenerationError("unsupported_parameters")
        body.update(output_format=output, face_enhancement=False)
    else:
        if config.get("outputFormat", "mp4") != "mp4":
            raise GenerationError("unsupported_parameters")
        body["H264_output"] = True
    return f"{FAL_QUEUE}/{model}", {}, body


def fal_topaz_result_endpoint(snapshot: dict, task_id: str) -> str:
    fal_topaz_model(snapshot)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", task_id):
        raise GenerationError("invalid_provider_task_id")
    return f"{FAL_QUEUE}/topaz/upscale/requests/{task_id}"


def parse_fal_topaz(body: dict, adapter: str, *, submitted: bool, task_id: str | None):
    if submitted:
        identity = body.get("request_id")
        if not isinstance(identity, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", identity):
            raise GenerationError("invalid_response", accepted_unknown=True)
        return GenerationResult("submitted", adapter, identity)
    if body.get("request_id", task_id) != task_id:
        raise GenerationError("invalid_response")
    if body.get("status") in {"IN_QUEUE", "IN_PROGRESS"}:
        return GenerationResult("submitted", adapter, task_id)
    if body.get("error") or body.get("status") in {"FAILED", "CANCELED", "CANCELLED"}:
        return GenerationResult("failed", adapter, task_id, error={"code": "provider_failed"})
    kind = FAL_TOPAZ_ADAPTERS[adapter]
    file = body.get(kind)
    url = file.get("url") if isinstance(file, dict) else None
    if not isinstance(url, str) or not url.startswith("https://"):
        raise GenerationError("invalid_response")
    return GenerationResult(
        "succeeded", adapter, task_id, outputs=[{"url": url, "media_type": kind}]
    )
