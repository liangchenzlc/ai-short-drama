"""Volcengine Seedream Images (single images, edits and legacy groups)."""

import re

from short_drama.ai.adapters.image.common import (
    image_capabilities,
    image_input,
    parse_images,
    unsupported,
    unsupported_poll,
)
from short_drama.ai.adapters.image.sizes import image_size
from short_drama.ai.gateway.endpoints import endpoint
from short_drama.ai.types import GenerationResult

ARK_IMAGE = "ark_images.v1"
SINGLE_IMAGE_MODELS = (
    "doubao-seedream-5-5",
    "doubao-seedream-5-0-pro",
    "doubao-seedream-5-0-flash",
)
IMAGE_RATIOS = ("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "21:9")


def ark_image_capability(model: str) -> dict:
    model = model.lower()
    tiers, _, _ = _seedream_sizes(model)
    return {
        "references": {
            "promptMaxChars": 32000,
            "maxImages": 10 if model.startswith(SINGLE_IMAGE_MODELS) else 14,
            "maxImageBytes": 30 * 1024**2,
            "maskSupported": False,
        },
        "size": {
            "parameter": "size",
            "values": [*IMAGE_RATIOS, "auto"],
            "default": "1:1",
            "allowCustom": True,
        },
        "quality": {"supported": True, "values": list(tiers), "default": "2K"},
        "transparentBackground": {
            "supported": model.startswith("doubao-seedream-5-5"),
            "default": False,
        },
        "responseFormat": {"supported": False},
        "outputFormat": {"supported": False},
        "maxOutputs": 1,
    }


def _seedream_sizes(model):
    if model.startswith(SINGLE_IMAGE_MODELS):
        return ("1K", "1.5K", "2K"), 921_600, 4_624_220
    if model.startswith("doubao-seedream-5-0"):
        return ("2K", "3K", "4K"), 3_686_400, 16_777_216
    if model.startswith("doubao-seedream-4-5"):
        return ("2K", "4K"), 3_686_400, 16_777_216
    return ("1K", "2K", "4K"), 921_600, 16_777_216


def _size(value):
    model, canvas = value.model.lower(), value.canvas
    tiers, minimum, maximum = _seedream_sizes(model)
    if canvas is not None:
        size = canvas.size.upper()
        if size in ("AUTO", ""):
            return canvas.quality.upper() if canvas.quality.upper() in tiers else "2K"
        if ":" in size:
            size = image_size(
                {
                    "aspect": size,
                    "resolution": canvas.quality.upper()
                    if canvas.quality.upper() in tiers
                    else "2K",
                },
                family="ark",
                model=model,
            )
    else:
        if not value.parameters.get("aspect") and value.parameters.get("resolution") in tiers:
            return value.parameters["resolution"]
        size = image_size(value.parameters, family="ark", model=model)
        if size is None:
            return None
    if size in tiers:
        return size
    if (
        canvas is None
        and (tier := value.parameters.get("resolution")) in {"1K", "1.5K", "2K", "3K", "4K"}
        and tier not in tiers
    ):
        unsupported()
    if match := re.fullmatch(r"([0-9]+)[xX]([0-9]+)", size):
        w, h = map(int, match.groups())
        if minimum <= w * h <= maximum and 1 / 16 <= w / h <= 16:
            return f"{w}x{h}"
    unsupported()


class ArkImagesAdapter:
    adapter_id = ARK_IMAGE

    def capabilities(self, snapshot: dict) -> dict:
        profile = ark_image_capability(snapshot["model_key"])
        return {
            **image_capabilities(references=True),
            "image_input": {
                "resolutions": profile["quality"]["values"],
                "max_references": profile["references"]["maxImages"],
            },
        }

    def build_submission(self, snapshot: dict, request: dict) -> tuple[str, dict, dict]:
        value = image_input(snapshot, request)
        model = value.model.lower()
        modern = model.startswith(SINGLE_IMAGE_MODELS)
        group = not modern and model.startswith(("doubao-seedream-4-", "doubao-seedream-5-0"))
        if len(value.references) > (10 if modern else 14):
            unsupported()
        body = {"model": value.model, "prompt": value.prompt, "response_format": "b64_json"}
        if size := _size(value):
            body["size"] = size
        if value.references:
            body["image"] = value.references[0] if len(value.references) == 1 else value.references
        if modern or model.startswith("doubao-seedream-5-0"):
            body["output_format"] = "png"
        canvas = value.canvas
        if canvas is not None:
            if value.count != 1 or canvas.mask_media_id:
                unsupported()
            if canvas.transparent_background:
                if not model.startswith("doubao-seedream-5-5") and not (
                    modern
                    and len(value.references) == 1
                    and request.get("input", {}).get("reference_media_ids")
                ):
                    unsupported()
                body["background"] = "transparent"
            body["watermark"] = False
        if group:
            body["sequential_image_generation"] = "auto" if value.count > 1 else "disabled"
            if value.count > 1:
                body["sequential_image_generation_options"] = {
                    "max_images": min(value.count, 15 - len(value.references))
                }
        return endpoint(snapshot["base_url"], "/images/generations", self.adapter_id), {}, body

    def parse_result(self, body: dict, *, submitted: bool, task_id=None) -> GenerationResult:
        return parse_images(body, self.adapter_id, submitted=submitted, task_id=task_id)

    def poll_endpoint(self, snapshot: dict, task_id: str) -> str:
        return unsupported_poll()
