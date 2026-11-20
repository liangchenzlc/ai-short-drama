"""MJ Proxy Imagine and the provider's split-image result contract."""

import re
from urllib.parse import urljoin

from short_drama.ai.adapters.image.aipai_images import image_options
from short_drama.ai.adapters.image.common import (
    ImageInput,
    image_capabilities,
    image_input,
    image_task_id,
    invalid_response,
    parse_images,
    unsupported,
)
from short_drama.ai.adapters.image.image_operations import is_image_operation
from short_drama.ai.gateway.transport import validated_url
from short_drama.ai.types import GenerationResult

MIDJOURNEY_IMAGES = "midjourney_images.v1"
MIDJOURNEY_OUTPUT_COUNT = 4


def _prompt(value: ImageInput, *, speed: str | None) -> str:
    aspect, quality = image_options(value)
    flags = set(value.prompt.split())
    additions = []
    if value.model.casefold() == "midjourney-v8.2" and not flags & {"--v", "--version"}:
        additions.append("--v 8.2")
    hd = "--hd" in flags or ("--sd" not in flags and quality in {"2K", "MEDIUM", "HIGH", "HD"})
    if aspect != "auto" and not flags & {"--ar", "--aspect"}:
        match = re.fullmatch(r"([1-9]\d{0,4}):([1-9]\d{0,4})", aspect)
        if not match:
            unsupported()
        width, height = map(int, match.groups())
        if max(width, height) > min(width, height) * (4 if hd else 14):
            unsupported()
        additions.append(f"--ar {aspect}")
    if not flags & {"--sd", "--hd"}:
        if quality not in {"AUTO", "1K", "2K", "1024", "STANDARD", "LOW", "MEDIUM", "HIGH", "HD"}:
            unsupported()
        additions.append("--hd" if hd else "--sd")
    if speed in ("fast", "relax") and not flags & {"--fast", "--relax", "--turbo"}:
        additions.append(f"--{speed}")
    return " ".join((value.prompt, *additions))


class MidjourneyImagesAdapter:
    adapter_id = MIDJOURNEY_IMAGES

    def capabilities(self, snapshot: dict) -> dict:
        return {**image_capabilities(references=True), "parameters": ["aspect", "resolution"]}

    def build_submission(self, snapshot: dict, request: dict) -> tuple[str, dict, dict]:
        value = image_input(snapshot, request)
        if (
            is_image_operation(request)
            or len(value.references) > 16
            or (
                value.canvas and (value.canvas.mask_media_id or value.canvas.transparent_background)
            )
        ):
            unsupported()
        defaults = (snapshot.get("runtime_profile") or {}).get("default_options") or {}
        prompt = _prompt(value, speed=defaults.get("speed"))
        if value.references and not request["input"].get("reference_media_ids"):
            prompt = " ".join((*value.references, prompt))
        url = urljoin(validated_url(snapshot["base_url"]), "/mj/submit/imagine")
        return url, {}, {"model": value.model, "prompt": prompt}

    def poll_endpoint(self, snapshot: dict, task_id: str) -> str:
        return urljoin(
            validated_url(snapshot["base_url"]), f"/mj/task/{image_task_id(task_id)}/fetch"
        )

    def parse_result(self, body: dict, *, submitted: bool, task_id=None) -> GenerationResult:
        if not isinstance(body, dict):
            invalid_response(submitted=submitted)
        if submitted:
            code = body.get("code")
            if type(code) is not int:
                invalid_response(submitted=True)
            if code not in {1, 21, 22}:
                return GenerationResult("failed", self.adapter_id)
            identifier = image_task_id(body.get("result"), submitted=True)
            return GenerationResult("submitted", self.adapter_id, provider_task_id=identifier)
        identifier = image_task_id(task_id)
        if body.get("id") not in (None, identifier):
            invalid_response(submitted=False)
        status, split = body.get("status"), body.get("splitStatus")
        if status == "FAILURE":
            return GenerationResult("failed", self.adapter_id, provider_task_id=identifier)
        if status == "SUCCESS" and split in ("failed", "expired"):
            return GenerationResult(
                "failed",
                self.adapter_id,
                provider_task_id=identifier,
                error={
                    "code": "midjourney_split_failed"
                    if split == "failed"
                    else "midjourney_output_expired"
                },
            )
        if status != "SUCCESS" or split != "succeeded":
            return GenerationResult("submitted", self.adapter_id, provider_task_id=identifier)
        images = body.get("images")
        indexes = range(1, MIDJOURNEY_OUTPUT_COUNT + 1)
        if (
            not isinstance(images, list)
            or len(images) != MIDJOURNEY_OUTPUT_COUNT
            or not all(
                isinstance(image, dict) and type(image.get("index")) is int for image in images
            )
        ):
            invalid_response(submitted=False)
        by_index = {image["index"]: {"url": image.get("url")} for image in images}
        if by_index.keys() != set(indexes):
            invalid_response(submitted=False)
        return parse_images(
            {"data": [by_index[index] for index in indexes]},
            self.adapter_id,
            submitted=False,
            task_id=identifier,
        )
