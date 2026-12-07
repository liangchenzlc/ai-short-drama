"""Deployment input only; accepted tasks always use database and object-store versions."""

import io
import json
from importlib.resources import files
from zipfile import ZIP_DEFLATED, ZipFile

from pydantic import BaseModel, ConfigDict, Field

from short_drama.agent.tools.registry import get_spec
from short_drama.schemas.skills.catalog.skill import SkillCreate
from short_drama.service.skills.packages.skill_package import parse_skill_import


class BuiltinSkillPackage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    content_version: int = Field(gt=0)
    capability: str
    content: SkillCreate


def _package_files(node, prefix: str = "") -> list[tuple[str, bytes]]:
    entries = []
    for child in sorted(node.iterdir(), key=lambda entry: entry.name):
        if child.name.startswith(".") or child.name == "__pycache__":
            continue
        relative = f"{prefix}/{child.name}" if prefix else child.name
        if child.is_dir():
            entries.extend(_package_files(child, relative))
        elif child.is_file():
            entries.append((relative, child.read_bytes()))
    return entries


def builtin_skill_packages(*, tool_lookup=get_spec, root=None) -> list[BuiltinSkillPackage]:
    root = (
        files("short_drama").joinpath("agent", "skill", "builtin_skill_data")
        if root is None
        else root
    )
    catalog = json.loads(root.joinpath("catalog.json").read_text(encoding="utf-8"))
    result = []
    for item in catalog:
        package = root.joinpath(item["directory"])
        entries = _package_files(package)
        existing = {path for path, _ in entries}
        output = io.BytesIO()
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            for path, data in entries:
                archive.writestr(path, data)
            if (
                item.get("upstream") == "drama-skills"
                and "references/upstream-license.txt" not in existing
            ):
                archive.writestr(
                    "references/upstream-license.txt",
                    root.joinpath("LICENSE-drama-skills.txt").read_bytes(),
                )
        preview = parse_skill_import(
            output.getvalue(), item["directory"] + ".zip", tool_lookup=tool_lookup
        )
        if len(preview.units) != 1:
            raise ValueError(f"Builtin Skill {item['key']} must contain exactly one unit")
        (unit,) = preview.units
        if not unit.compatible:
            raise ValueError(f"Builtin Skill {item['key']} is incompatible: {unit.issues}")
        result.append(
            BuiltinSkillPackage(
                key=item["key"],
                content_version=item["content_version"],
                capability=item["capability"],
                content=SkillCreate.model_validate(unit.draft.model_dump()),
            )
        )
    if len({item.key for item in result}) != len(result):
        raise ValueError("Builtin Skill identities must be unique")
    return result
