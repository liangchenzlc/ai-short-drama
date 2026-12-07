"""Shared reference types and size guard for standard workbench write schemas."""

import json
from typing import Annotated

from pydantic import Field

from short_drama.schemas.base import Identifier

LocalKey = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")]
ObjectReference = Identifier | Annotated[str, Field(pattern=r"^\$[A-Za-z][A-Za-z0-9_-]{0,39}$")]


def assert_patch_size(model) -> None:
    if len(json.dumps(model.model_dump(mode="json"), ensure_ascii=False).encode("utf-8")) > 1048576:
        raise ValueError("单批写入载荷不能超过 1 MiB")
