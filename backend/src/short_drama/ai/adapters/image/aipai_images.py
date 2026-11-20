"""AI Pai's asynchronous Images and synchronous Nano Banana contracts."""

import re

from short_drama.ai.adapters.image.common import (
    ImageInput,
    image_capabilities,
    image_input,
    image_task_id,
    invalid_response,
    parse_images,
    unsupported,
    unsupported_poll,
)
from short_drama.ai.adapters.image.sizes import image_size
from short_drama.ai.gateway.endpoints import endpoint
from short_drama.ai.types import GenerationResult

AIPAI_ASYNC_IMAGES = "aipai_async_images.v1"
NANO_BANANA_IMAGES = "nano_banana_images.v1"

AIPAI_SIZES = {
    "1:1": "1024x1024",
    "16:9": "1536x864",
    "9:16": "864x1536",
    "4:3": "1536x1152",
    "3:4": "1152x1536",
    "3:2": "1536x1024",
    "2:3": "1024x1536",
    "5:4": "1536x1232",
    "4:5": "1232x1536",
    "21:9": "1536x656",
}
QUALITY_TIERS = {"1K", "2K", "4K"}
QUALITY_ALIASES = {
    "1024": "1K",
    "LOW": "1K",
    "STANDARD": "1K",
    "MEDIUM": "2K",
    "HD": "2K",
    "HIGH": "4K",
}


def image_options(value: ImageInput) -> tuple[str, str]:
    if value.canvas is not None:
        return value.canvas.size, value.canvas.quality.upper()
    return value.parameters.get("aspect", "auto"), value.parameters.get(
        "resolution", "auto"
    ).upper()


def _task_path(edit: bool) -> str:
    return "/images/edits/tasks" if edit else "/images/generations/tasks"


class AipaiAsyncImagesAdapter:
    adapter_id = AIPAI_ASYNC_IMAGES

    def capabilities(self, snapshot: dict) -> dict:
        return image_capabilities(references=True)

    def build_submission(self, snapshot: dict, request: dict) -> tuple[str, dict, dict]:
        value = image_input(snapshot, request)
        if len(value.references) > 16 or (
            value.canvas and (value.canvas.mask_media_id or value.canvas.transparent_background)
        ):
            unsupported()
        aspect, quality = image_options(value)
        quality = QUALITY_ALIASES.get(quality, quality)
        body = {
            "model": value.model,
            "prompt": value.prompt,
            "n": value.count,
            "response_format": "url",
        }
        if re.fullmatch(r"\d{2,5}X\d{2,5}", quality) and value.canvas is None:
            body["size"] = image_size(value.parameters, family="openai", model=value.model)
        else:
            if quality not in {"AUTO", *QUALITY_TIERS}:
                unsupported()
            if aspect in AIPAI_SIZES:
                body["size"] = AIPAI_SIZES[aspect]
            elif re.fullmatch(r"\d{2,5}x\d{2,5}", aspect):
                body["size"] = aspect
            elif aspect != "auto":
                unsupported()
            if quality != "AUTO":
                body["quality"] = quality
        if value.references:
            body["image"] = value.references
        return (
            endpoint(snapshot["base_url"], _task_path(bool(value.references)), self.adapter_id),
            {},
            body,
        )

    def poll_endpoint(self, snapshot: dict, task_id: str) -> str:
        path = _task_path(snapshot.get("image_task_is_edit", False))
        return endpoint(snapshot["base_url"], f"{path}/{image_task_id(task_id)}", self.adapter_id)

    def parse_result(self, body: dict, *, submitted: bool, task_id=None) -> GenerationResult:
        if not isinstance(body, dict):
            invalid_response(submitted=submitted)
        identifier = image_task_id(
            body.get("task_id") if submitted else task_id, submitted=submitted
        )
        if body.get("task_id") not in (None, identifier):
            invalid_response(submitted=submitted)
        status = body.get("status")
        if status == "completed":
            return parse_images(
                body.get("response"), self.adapter_id, submitted=submitted, task_id=identifier
            )
        if status == "failed":
            return GenerationResult("failed", self.adapter_id, provider_task_id=identifier)
        if status in ("queued", "in_progress", "submission_unknown", "terminated") or (
            submitted and status is None
        ):
            return GenerationResult("submitted", self.adapter_id, provider_task_id=identifier)
        invalid_response(submitted=submitted)


class NanoBananaImagesAdapter:
    adapter_id = NANO_BANANA_IMAGES

    def capabilities(self, snapshot: dict) -> dict:
        return image_capabilities(references=True)

    def build_submission(self, snapshot: dict, request: dict) -> tuple[str, dict, dict]:
        value = image_input(snapshot, request)
        if len(value.references) > 10 or (
            value.canvas and (value.canvas.mask_media_id or value.canvas.transparent_background)
        ):
            unsupported()
        aspect, quality = image_options(value)
        quality = QUALITY_ALIASES.get(quality, quality)
        ratios = {*AIPAI_SIZES, "auto"}
        if value.model.casefold() == "nano banana 2":
            ratios.update(("1:4", "1:8", "4:1", "8:1"))
        if aspect not in ratios or quality not in {"AUTO", *QUALITY_TIERS}:
            unsupported()
        body = {"model": value.model, "prompt": value.prompt, "n": 1, "response_format": "url"}
        if aspect != "auto":
            body["aspect_ratio"] = aspect
        if quality != "AUTO":
            body["output_resolution"] = quality
        if value.references:
            body["image"] = value.references
        suffix = "/images/edits" if value.references else "/images/generations"
        return endpoint(snapshot["base_url"], suffix, self.adapter_id), {}, body

    def parse_result(self, body: dict, *, submitted: bool, task_id=None) -> GenerationResult:
        return parse_images(body, self.adapter_id, submitted=submitted)

    def poll_endpoint(self, snapshot: dict, task_id: str) -> str:
        return unsupported_poll()
