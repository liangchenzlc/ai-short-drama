"""Shared UTF-8 bound for saved writing and generation selections."""

from typing import Annotated

from pydantic import AfterValidator


def writing_text(value: str) -> str:
    if len(value.encode("utf-8")) > 1024**2:
        raise ValueError("正文不能超过 1 MiB（UTF-8）")
    return value


WritingText = Annotated[str, AfterValidator(writing_text)]
