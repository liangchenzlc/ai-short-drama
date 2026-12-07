"""Decode bounded, non-executable skill imports in memory; never extract to disk."""

import base64
import hashlib
import io
import json
import posixpath
import re
import stat
import unicodedata
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZipFile

import yaml
from pydantic import ValidationError
from yaml.events import AliasEvent

from short_drama.core.exceptions import WorkflowError
from short_drama.schemas.skills.catalog.skill import (
    IMAGE_SUFFIXES,
    MAX_IMPORT_BYTES,
    MAX_IMPORT_FILES,
    MAX_IMPORT_UNITS,
    MAX_PACKAGE_BYTES,
    MAX_PACKAGE_FILES,
    MAX_RESOURCE_BYTES,
    MAX_SKILL_BYTES,
    SCRIPT_SUFFIXES,
    TEXT_FILENAMES,
    TEXT_SUFFIXES,
    SkillCreate,
    SkillImportDraft,
    SkillImportPreview,
    SkillImportUnit,
    SkillMetadata,
    SkillResourceInput,
    bounded_text,
    resource_path,
)

MAX_FRONTMATTER_BYTES = 65536


def invalid_package(message: str) -> WorkflowError:
    return WorkflowError("invalid_agent_skill_package", message, 422)


class PackageLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(AliasEvent):
            raise invalid_package("Skill 元数据不支持 YAML 别名")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result:
                raise invalid_package("Skill 元数据的键须为不重复的字符串")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def text_content(data: bytes, maximum: int) -> str:
    if len(data) > maximum:
        raise invalid_package("Skill 文件超过允许的文本体积")
    try:
        return bounded_text(data.decode("utf-8"), maximum)
    except (UnicodeDecodeError, ValueError):
        raise invalid_package("Skill 文件须为不含 NUL 的 UTF-8 文本") from None


def markdown_parts(content: str) -> tuple[dict, str]:
    content = content.removeprefix("\ufeff")
    if not content.strip():
        raise invalid_package("SKILL.md 必须包含正文")
    if not content.startswith("---\n") and not content.startswith("---\r\n"):
        return {}, content
    lines = content.splitlines(keepends=True)
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
    if end is None:
        raise invalid_package("Skill 元数据缺少结束分隔符")
    header = "".join(lines[1:end])
    if len(header.encode("utf-8")) > MAX_FRONTMATTER_BYTES:
        raise invalid_package("Skill 元数据不能超过 64 KiB")
    try:
        metadata = yaml.load(header, Loader=PackageLoader)
    except (yaml.YAMLError, RecursionError):
        raise invalid_package("Skill 元数据不是有效的受限 YAML") from None
    if not isinstance(metadata, dict):
        raise invalid_package("Skill 元数据须为对象")
    body = "".join(lines[end + 1 :])
    if not body.strip():
        raise invalid_package("SKILL.md 必须包含正文")
    return metadata, body


def local_reference_issues(instructions: str, resources: list[SkillResourceInput]) -> list[str]:
    rows = [
        (item["path"], item.get("content", ""))
        if isinstance(item, dict)
        else (item.path, item.content)
        for item in resources
    ]
    available = {path for path, _ in rows} | {"SKILL.md"}
    issues = []
    for path, text in [("SKILL.md", instructions), *rows]:
        if PurePosixPath(path).suffix.lower() != ".md":
            continue
        for target in re.findall(r"\[[^\]]*\]\(([^\s)]+)(?:\s+[^)]*)?\)", text):
            target = target.strip("<>")
            try:
                external = bool(urlsplit(target).scheme)
            except ValueError:
                issues.append(f"{path} 含无法识别的引用：{target}")
                continue
            if external or target.startswith(("#", "//")):
                continue
            local = unquote(target.split("#", 1)[0])
            if not local:
                continue
            combined = posixpath.normpath(str(PurePosixPath(path).parent / local))
            if combined == "SKILL.md":
                continue
            try:
                normalized = resource_path(combined)
            except ValueError:
                issues.append(f"{path} 引用了不支持的本地路径：{target}")
            else:
                if normalized not in available:
                    issues.append(f"{path} 缺少引用文件：{normalized}")
    return list(dict.fromkeys(issues))


def package_digest(metadata: dict, instructions: str, resources: list[dict]) -> str:
    manifest = [
        {key: item[key] for key in ("path", "kind", "byte_size", "checksum_sha256")}
        for item in sorted(resources, key=lambda item: item["path"])
    ]
    value = {"metadata": metadata, "instructions": instructions, "resources": manifest}
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _tool_modes(name, tool_lookup):
    if tool_lookup is None:
        raise WorkflowError("tool_catalog_unavailable", "平台工具目录尚未初始化", 503)
    spec = tool_lookup(name)
    if spec is None:
        raise KeyError(name)
    return spec.modes


def platform_tool_issues(names: list[str], tool_lookup=None) -> list[str]:
    issues = []
    for name in names:
        try:
            _tool_modes(name, tool_lookup)
        except KeyError:
            issues.append(
                f"外部工具来源尚未接入：{name}"
                if name.startswith(("mcp__", "external__"))
                else f"平台未提供必需工具：{name}"
            )
    return issues


def mode_tool_issues(names: list[str], modes: list[str], tool_lookup=None) -> list[str]:
    for name in names:
        try:
            supported = _tool_modes(name, tool_lookup)
        except KeyError:
            continue
        if supported and not set(modes) <= supported:
            return ["所选模式不支持这个方法需要的能力"]
    return []


def source_metadata(metadata: dict) -> dict:
    extra = metadata.get("metadata", {})
    if not isinstance(extra, dict):
        raise invalid_package("metadata 必须为对象")
    if not metadata.get("name") or not metadata.get("description"):
        raise invalid_package("SKILL.md 须提供名称和用途")
    allowed = metadata.get("allowed-tools", [])
    if not (
        isinstance(allowed, str)
        or isinstance(allowed, list)
        and all(isinstance(item, str) for item in allowed)
    ):
        raise invalid_package("allowed-tools 必须为文本或文本列表")
    if not isinstance(metadata.get("compatibility", ""), str):
        raise invalid_package("compatibility 必须为文本")
    modes = extra.get("short-drama-modes", "standard,infinite_canvas")
    tools = extra.get("short-drama-required-tools", [])
    if isinstance(tools, str):
        tools = re.split(r"[\s,]+", tools.strip()) if tools.strip() else []
    return dict(
        name=extra.get("short-drama-display-name") or metadata["name"],
        slug=metadata["name"],
        description=metadata["description"],
        modes=modes.split(",") if isinstance(modes, str) else modes,
        tags=extra.get("short-drama-tags", []),
        required_tools=tools,
        source=metadata.get("license", ""),
        exclusions=extra.get("short-drama-exclusions", ""),
    )


def default_resource_kind(path: str) -> str:
    suffix = PurePosixPath(path).suffix.lower()
    return (
        "script"
        if suffix in SCRIPT_SUFFIXES and path.startswith("scripts/")
        else "image"
        if suffix in IMAGE_SUFFIXES
        else "template"
        if path.startswith("assets/")
        else "reference"
    )


def package_markdown(metadata: dict, instructions: str, resources: list[dict]) -> str:
    extra = {
        "short-drama-display-name": metadata["name"],
        "short-drama-modes": ",".join(metadata["modes"]),
        "short-drama-tags": metadata["tags"],
        "short-drama-exclusions": metadata["exclusions"],
        "short-drama-required-tools": metadata["required_tools"],
    }
    kinds = {
        item["path"]: item["kind"]
        for item in resources
        if item["kind"] != default_resource_kind(item["path"])
    }
    if kinds:
        extra["short-drama-resource-kinds"] = kinds
    source = metadata.get("source_markdown")
    if source is not None:
        header, body = markdown_parts(source)
        try:
            previous = SkillMetadata.model_validate(source_metadata(header)).model_dump()
        except ValidationError:
            raise invalid_package("原始 SKILL.md 的元数据格式不正确") from None
        current = {key: metadata[key] for key in SkillMetadata.model_fields}
        declared = header.get("metadata", {}).get("short-drama-resource-kinds", {})
        matching_kinds = all(
            declared.get(item["path"], default_resource_kind(item["path"])) == item["kind"]
            for item in resources
        ) and all(path in {item["path"] for item in resources} for path in declared)
        if previous == current and body == instructions and matching_kinds:
            return source
        merged = dict(header.get("metadata", {}))
        if (merged.get("short-drama-display-name") or metadata["slug"]) != metadata["name"]:
            merged["short-drama-display-name"] = metadata["name"]
        for key, field in (
            ("short-drama-modes", "modes"),
            ("short-drama-tags", "tags"),
            ("short-drama-exclusions", "exclusions"),
            ("short-drama-required-tools", "required_tools"),
        ):
            if previous[field] != metadata[field]:
                merged[key] = extra[key]
        if declared or kinds:
            merged["short-drama-resource-kinds"] = kinds
        if merged:
            header["metadata"] = merged
        header["name"] = metadata["slug"]
        header["description"] = metadata["description"]
        if previous["source"] != metadata["source"]:
            header["license"] = metadata["source"]
        return (
            "---\n"
            + yaml.safe_dump(header, allow_unicode=True, sort_keys=False)
            + "---\n"
            + instructions
        )
    header = dict(name=metadata["slug"], description=metadata["description"], metadata=extra)
    if metadata["source"]:
        header["license"] = metadata["source"]
    return (
        "---\n"
        + yaml.safe_dump(header, allow_unicode=True, sort_keys=False)
        + "---\n"
        + instructions
    )


def validate_package_size(metadata: dict, instructions: str, resources: list[dict]) -> None:
    main = metadata.get("source_markdown") or package_markdown(metadata, instructions, resources)
    size = len(main.encode("utf-8"))
    if (
        size > MAX_SKILL_BYTES
        or size + sum(item["byte_size"] for item in resources) > MAX_PACKAGE_BYTES
    ):
        raise invalid_package("SKILL.md 连同元数据不能超过 64 KiB，完整包不能超过 1 MiB")


def _archive(data: bytes) -> list[tuple[str, bytes | None]]:
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if not 1 <= len(infos) <= MAX_IMPORT_FILES * 2:
                raise invalid_package("ZIP 目录项过多或为空")
            file_infos = [info for info in infos if not info.is_dir()]
            if (
                len(file_infos) > MAX_IMPORT_FILES
                or sum(info.file_size for info in file_infos) > MAX_IMPORT_BYTES
            ):
                raise invalid_package("文件集合不能超过 512 个文件或 8 MiB")
            entries = []
            for info in infos:
                if info.flag_bits & 1 or stat.S_IFMT(info.external_attr >> 16) not in {
                    0,
                    stat.S_IFREG,
                    stat.S_IFDIR,
                }:
                    raise invalid_package("ZIP 含加密或非普通文件")
                if info.is_dir():
                    entries.append((info.filename.rstrip("/"), None))
                    continue
                with archive.open(info) as source:
                    content = source.read(info.file_size + 1)
                if len(content) != info.file_size:
                    raise invalid_package("ZIP 文件体积与声明不一致")
                entries.append((info.filename, content))
            return entries
    except (BadZipFile, NotImplementedError, RuntimeError, OSError):
        raise invalid_package("无法读取 Skill ZIP 包；请核对压缩格式和文件完整性") from None


def parse_skill_import(data: bytes, filename: str, *, tool_lookup=None) -> SkillImportPreview:
    name = PurePosixPath(filename.replace("\\", "/")).name[:255]
    if not 0 < len(data) <= MAX_IMPORT_BYTES:
        raise invalid_package("导入文件须大于零且不超过 8 MiB")
    if name.lower().endswith(".md"):
        entries = [("SKILL.md", data)]
    elif name.lower().endswith(".zip"):
        entries = _archive(data)
    else:
        raise invalid_package("仅支持 Markdown 和 ZIP Skill 包")
    return _parse_tree(entries, name, tool_lookup=tool_lookup)


def parse_skill_directory(
    files: list[tuple[str, bytes]], *, tool_lookup=None
) -> SkillImportPreview:
    return _parse_tree(files, None, tool_lookup=tool_lookup)


def _file_tree(entries: list[tuple[str, bytes | None]]) -> dict[str, bytes]:
    if (
        not entries
        or sum(content is not None for _, content in entries) > MAX_IMPORT_FILES
        or sum(len(content) for _, content in entries if content is not None) > MAX_IMPORT_BYTES
    ):
        raise invalid_package("文件集合须包含 1–512 个文件且不能超过 8 MiB")
    normalized, seen = [], set()
    for raw_path, content in entries:
        path = unicodedata.normalize("NFC", raw_path.replace("\\", "/"))
        parts = path.split("/")
        if (
            not path
            or any(part in {"", ".", ".."} or part.endswith((".", " ")) for part in parts)
            or any(ord(character) < 32 or character in ":%?#" for character in path)
            or len(parts) > 12
            or len(path.encode()) > 320
            or path.casefold() in seen
        ):
            raise invalid_package("文件集合含重复或越界路径")
        seen.add(path.casefold())
        normalized.append((path, content))
    file_paths = {path.casefold() for path, content in normalized if content is not None}
    if any(
        str(parent).casefold() in file_paths
        for path, _ in normalized
        for parent in PurePosixPath(path).parents
        if str(parent) != "."
    ):
        raise invalid_package("文件不能同时作为目录")
    return {path: content for path, content in normalized if content is not None}


def _parse_tree(entries, filename, *, tool_lookup) -> SkillImportPreview:
    files = _file_tree(entries)
    roots = [
        str(PurePosixPath(path).parent) for path in files if PurePosixPath(path).name == "SKILL.md"
    ]
    if not 1 <= len(roots) <= MAX_IMPORT_UNITS:
        raise invalid_package("文件集合须包含 1–32 个 SKILL.md 单元")
    groups = {root: {} for root in roots}
    ignored = []
    for path, content in files.items():
        owners = [root for root in roots if root == "." or path.startswith(root + "/")]
        if not owners:
            ignored.append(path)
            continue
        root = max(owners, key=lambda value: len(PurePosixPath(value).parts))
        relative = path if root == "." else path[len(root) + 1 :]
        maximum = MAX_SKILL_BYTES if relative == "SKILL.md" else MAX_RESOURCE_BYTES
        if len(content) > maximum:
            raise invalid_package(f"SKILL.md 不能超过 64 KiB，单资源不能超过 256 KiB：{path}")
        if relative != "SKILL.md":
            try:
                resource_path(relative)
            except ValueError:
                raise invalid_package(f"资料路径不符合受限格式：{path}") from None
        groups[root][relative] = content
    units = []
    for root, group in groups.items():
        size = sum(map(len, group.values()))
        if (
            len(group["SKILL.md"]) > MAX_SKILL_BYTES
            or len(group) > MAX_PACKAGE_FILES
            or size > MAX_PACKAGE_BYTES
        ):
            raise invalid_package(f"单元 {root} 不能超过 64 个文件或 1 MiB")
        try:
            unit = _parse_unit(group, root, tool_lookup=tool_lookup)
        except WorkflowError as error:
            if error.code != "invalid_agent_skill_package":
                raise
            unit = SkillImportUnit(
                relative_root=root,
                draft=None,
                compatible=False,
                issues=[error.message],
                files=[
                    {"path": path, "byte_size": len(content), "supported": True}
                    for path, content in group.items()
                ],
                byte_size=size,
            )
        units.append(unit)
    return SkillImportPreview(
        filename=filename or next(iter(files)).split("/")[0][:255],
        units=units,
        ignored_paths=ignored,
        byte_size=sum(map(len, files.values())),
    )


def _parse_unit(files, root, *, tool_lookup):
    source = text_content(files["SKILL.md"], MAX_SKILL_BYTES)
    metadata, instructions = markdown_parts(source)
    if len(instructions.encode("utf-8")) > MAX_SKILL_BYTES:
        raise invalid_package("Skill 主指令正文不能超过 64 KiB")
    extra = metadata.get("metadata", {})
    if not isinstance(extra, dict):
        raise invalid_package("metadata 必须为对象")
    resources, issues, descriptions = [], [], []
    kinds = extra.get("short-drama-resource-kinds", {})
    if not isinstance(kinds, dict) or any(path not in files for path in kinds):
        raise invalid_package("资料类型声明须匹配包内真实路径")
    for path, content in files.items():
        if path == "SKILL.md":
            descriptions.append({"path": path, "byte_size": len(content), "supported": True})
            continue
        suffix = PurePosixPath(path).suffix.lower()
        supported = (
            suffix in TEXT_SUFFIXES | IMAGE_SUFFIXES
            or PurePosixPath(path).name.upper() in TEXT_FILENAMES
        )
        descriptions.append({"path": path, "byte_size": len(content), "supported": supported})
        if not supported:
            raise invalid_package(f"暂不支持此文件：{path}")
        try:
            resources.append(
                SkillResourceInput(
                    path=path,
                    kind=kinds.get(path, default_resource_kind(path)),
                    encoding="base64" if suffix in IMAGE_SUFFIXES else "utf-8",
                    content=base64.b64encode(content).decode()
                    if suffix in IMAGE_SUFFIXES
                    else text_content(content, MAX_RESOURCE_BYTES),
                )
            )
        except ValidationError:
            raise invalid_package(f"资料路径不符合受限格式：{path}") from None
    try:
        draft = SkillImportDraft(
            **source_metadata(metadata),
            instructions=instructions,
            resources=resources,
            source_markdown=source,
        )
        SkillCreate.model_validate(draft.model_dump())
    except ValidationError:
        raise invalid_package("Skill 名称、用途、适用模式或工具声明格式不正确") from None
    issues.extend(local_reference_issues(instructions, resources))
    issues.extend(platform_tool_issues(draft.required_tools, tool_lookup))
    return SkillImportUnit(
        relative_root=root,
        draft=draft,
        compatible=not issues,
        issues=issues,
        files=descriptions,
        byte_size=sum(len(content) for content in files.values()),
        tags_provided="short-drama-tags" in extra,
        mode_issues={
            "general": mode_tool_issues(
                draft.required_tools, ["standard", "infinite_canvas"], tool_lookup
            ),
            "standard": mode_tool_issues(draft.required_tools, ["standard"], tool_lookup),
            "infinite_canvas": mode_tool_issues(
                draft.required_tools, ["infinite_canvas"], tool_lookup
            ),
        },
    )
