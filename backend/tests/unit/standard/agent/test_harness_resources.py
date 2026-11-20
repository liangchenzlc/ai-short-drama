"""Resource boundary, exact method retention, and read-only package resources."""

import base64
import hashlib
import io
import json
import stat
import subprocess
from itertools import permutations
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
from PIL import Image

from short_drama.agent.resources.contracts import (
    HydrationIntent,
    ResourceRef,
    assert_reference_payload,
)
from short_drama.agent.resources.resolver import ResourceResolver, request_template
from short_drama.agent.tools.registry import get_spec
from short_drama.core.exceptions import WorkflowError
from short_drama.schemas.skills.catalog.skill import SkillCreate
from short_drama.service.skills.packages.skill_package import (
    parse_skill_directory,
    parse_skill_import,
)
from tests.support.assistant_http import provider as provider


def png():
    stream = io.BytesIO()
    Image.new("RGB", (64, 40), "red").save(stream, "PNG")
    return stream.getvalue()


class ObjectStore:
    def __init__(self):
        self.objects = {"minio://test/original.png": png()}
        self.reads = 0

    def open(self, uri):
        self.reads += 1
        return io.BytesIO(self.objects[uri])

    def upload(self, stream, *, length, content_type):
        data = stream.read()
        assert len(data) == length
        uri = f"minio://test/{hashlib.sha256(data).hexdigest()}.jpg"
        self.objects[uri] = data
        return SimpleNamespace(storage_locator=uri)

    def freeze_agent_resource(self, data, *, invocation_id, content_type):
        return self.upload(io.BytesIO(data), length=len(data), content_type=content_type)


def test_skill_text_resources_page_by_characters_without_losing_chinese_or_emoji(monkeypatch):
    from contextlib import nullcontext

    from short_drama.agent.skill import runtime
    from short_drama.agent.skill.contracts import ReadSkillResource
    from short_drama.agent.tools.contracts import TOOL_VERSION

    text = "开场🎬冲突升级，再见👋！"
    manifest = {
        "kind": "text",
        "checksum_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "byte_size": len(text.encode()),
    }
    operation = SimpleNamespace(status="running", execution_epoch=1)
    session = SimpleNamespace(scalar=lambda _: runtime.SKILL_RESOURCE, get=lambda *_: operation)
    factory = SimpleNamespace(begin=lambda: nullcontext(session))
    run = SimpleNamespace(message_version=1, lease_token="lease")
    monkeypatch.setattr("short_drama.agent.core.access.lock_run", lambda *_: (None, None, run))
    monkeypatch.setattr("short_drama.agent.core.fence.owns_execution", lambda *_: True)
    monkeypatch.setattr("short_drama.agent.task.queries.task_for_run", lambda *_: None)
    monkeypatch.setattr(runtime, "resource_manifest_locked", lambda *_, **__: manifest)
    monkeypatch.setattr(runtime, "read_resource_bytes", lambda *_: text)
    pages, offset = [], 0
    while offset is not None:
        values = ReadSkillResource(
            activation_id="1", path="references/story.md", offset=offset, limit=2
        )
        prepared = runtime.prepare_resource_read(
            factory, None, 1, 2, (1, "lease"), state={}, values=values
        )
        result = runtime.finish_resource_locked(
            session,
            None,
            None,
            SimpleNamespace(tool_version=TOOL_VERSION),
            values,
            prepared,
            state={},
        )
        assert result["content"] == text[offset : offset + 2]
        assert result["offset"] == offset and result["byte_size"] == len(text.encode())
        pages.append(result["content"])
        offset = result["next_offset"]
    assert "".join(pages) == text
    assert len(pages) == (len(text) + 1) // 2


@pytest.mark.parametrize("protocol", ["chat", "responses"])
@pytest.mark.parametrize(
    "detail,allowance", [("low", 2048), ("high", 4096), ("auto", 4096), (None, 4096)]
)
def test_managed_and_inline_images_use_the_same_detail_allowance(protocol, detail, allowance):
    from copy import deepcopy

    from short_drama.agent.context.budget import estimate_input_tokens

    options = {"detail": detail} if detail is not None else {}
    part = (
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA", **options}}
        if protocol == "chat"
        else {"type": "input_image", "image_url": "data:image/png;base64,AAAA", **options}
    )
    body = {"messages" if protocol == "chat" else "input": [{"role": "user", "content": [part]}]}
    normalized = deepcopy(body)
    binary = normalized[next(iter(normalized))][0]["content"][0]
    if protocol == "chat":
        binary["image_url"]["url"] = "[managed binary]"
    else:
        binary["image_url"] = "[managed binary]"
    text_cost = (
        len(json.dumps(normalized, ensure_ascii=False, separators=(",", ":")).encode()) + 2
    ) // 3
    assert estimate_input_tokens(body) - text_cost == allowance
    reference = {"image_ref": {"metadata": options}}
    assert (
        estimate_input_tokens(reference, references=True) - estimate_input_tokens(reference)
        == allowance
    )


@pytest.mark.parametrize("protocol", ["chat", "responses", "claude"])
@pytest.mark.parametrize("detail,allowance", [("low", 2048), ("high", 4096)])
@pytest.mark.parametrize("position", ["current", "stale", "withdrawn"])
def test_graph_media_projection_counts_only_the_current_frozen_group_without_io(
    protocol, detail, allowance, position
):
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    from short_drama.agent.context.budget import estimate_input_tokens
    from short_drama.agent.resources.graph import GraphResources
    from tests.unit.standard.agent.test_assistant_model_protocols import configured

    resolver = ResourceResolver(ObjectStore())
    intents = resolver.freeze(
        HydrationIntent(
            resource=ResourceRef(
                kind="image",
                ref_id="image:1",
                uri="minio://test/original.png",
                source="task_attachment",
                checksum=hashlib.sha256(png()).hexdigest(),
            ),
            purpose="比较细节",
            tool_call_id="pixels",
            invocation_id="turn:1",
            detail=detail,
        )
    )
    call = AIMessage(
        content="",
        id="old-group",
        tool_calls=[{"name": "workbench__read_image_content", "id": "pixels", "args": {}}],
    )
    result = ToolMessage(
        name="workbench__read_image_content",
        tool_call_id="pixels",
        id="old-image",
        content=json.dumps(
            {"hydration_intents": [intent.model_dump(mode="json") for intent in intents]}
        ),
    )
    messages = [HumanMessage(content="核对"), call, result]
    if position == "stale":
        messages.extend(
            [
                AIMessage(
                    content="已交付上一轮像素观察",
                    id="new-group",
                    tool_calls=[
                        {"name": "runtime__get_generation_policy", "id": "pixels", "args": {}}
                    ],
                ),
                ToolMessage(
                    content="{}",
                    id="new-policy",
                    tool_call_id="pixels",
                    name="runtime__get_generation_policy",
                ),
            ]
        )
    if position == "withdrawn":
        messages = messages[:1]
    messages.extend(
        [
            AIMessage(content="工作笔记", additional_kwargs={"task_context_kind": "working_notes"}),
            HumanMessage(
                content='{"task_plan":{"revision":"2","steps":[{"title":"核对图片","status":"in_progress"}]}}',
                id="task-plan:1",
                additional_kwargs={"task_context_pinned": True, "task_context_kind": "plan"},
            ),
            HumanMessage(content="当前目标"),
        ]
    )
    resources = GraphResources(
        None,
        configured("http://127.0.0.1:9", protocol),
        lambda: pytest.fail("容量计量不得读取媒体或访问存储"),
    )
    projection = resources.project_input(messages)
    assert_reference_payload(projection)
    text = json.dumps(projection, ensure_ascii=False)
    assert "data:image/" not in text
    if position == "current":
        assert '"image_ref"' in text
        assert intents[0].resource.checksum in text
        assert (
            estimate_input_tokens(projection, references=True) - estimate_input_tokens(projection)
            == allowance
        )
    else:
        assert '"image_ref"' not in text
        assert estimate_input_tokens(projection, references=True) == estimate_input_tokens(
            projection
        )
    if position == "stale":
        import asyncio

        candidate = [
            message for message in messages if message.id not in {"new-group", "new-policy"}
        ]

        async def scoped_projection(original):
            with resources.input_scope(original):
                await asyncio.sleep(0)
                value = await asyncio.to_thread(resources.project_input, candidate)
                return '"image_ref"' in json.dumps(value)

        async def parallel_candidates():
            return await asyncio.gather(scoped_projection(messages), scoped_projection(candidate))

        assert asyncio.run(parallel_candidates()) == [False, True]
        with pytest.raises(RuntimeError, match="cancelled input"):
            with resources.input_scope(messages):
                assert '"image_ref"' not in json.dumps(resources.project_input(candidate))
                raise RuntimeError("cancelled input")
        assert '"image_ref"' in json.dumps(resources.project_input(candidate))


@pytest.mark.parametrize("protocol", ["chat", "responses", "claude"])
def test_sdk_wire_keeps_parallel_media_results_together(provider, protocol, monkeypatch):
    import asyncio

    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    from short_drama.agent.gateway.contracts import ModelCallbacks
    from short_drama.agent.gateway.langchain import build_chat_model
    from short_drama.agent.resources.graph import GraphResources
    from tests.support.assistant_http import response
    from tests.unit.standard.agent.test_assistant_model_protocols import (
        SETTINGS,
        TOOL,
        claude_response,
        configured,
    )

    base, state = provider
    state["responses"] = [
        (200, claude_response() if protocol == "claude" else response(protocol, text="done"))
    ]
    resolver = ResourceResolver(ObjectStore())
    intents = resolver.freeze(
        HydrationIntent(
            resource=ResourceRef(
                kind="image",
                ref_id="image:parallel",
                uri="minio://test/original.png",
                source="task_attachment",
                checksum=hashlib.sha256(png()).hexdigest(),
            ),
            purpose="检查图片",
            tool_call_id="image",
            invocation_id="turn:parallel",
        )
    )
    messages = [
        HumanMessage(content="Inspect both"),
        AIMessage(
            content="",
            tool_calls=[{"id": name, "name": "lookup", "args": {}} for name in ("image", "policy")],
        ),
        ToolMessage(
            tool_call_id="image",
            content=json.dumps(
                {
                    "hydration_intents": [item.model_dump(mode="json") for item in intents],
                }
            ),
        ),
        ToolMessage(tool_call_id="policy", content="Policy result"),
        AIMessage(
            content="Working notes", additional_kwargs={"task_context_kind": "working_notes"}
        ),
        HumanMessage(content="Canonical goal"),
    ]
    resources = GraphResources(
        SimpleNamespace(settings=SETTINGS), configured(base, protocol), lambda: resolver
    )
    authorized, receipts = [], []
    monkeypatch.setattr(
        resources, "_authorize", lambda message, result: authorized.append(message.tool_call_id)
    )

    async def admit(payload):
        receipts.append(payload)

    model = build_chat_model(
        configured(base, protocol),
        "fixture-key",
        callbacks=ModelCallbacks(
            settings=SETTINGS,
            hydrate=resources.hydrate,
            before_send=admit,
            stream=False,
        ),
    )
    asyncio.run(model.bind_tools([TOOL]).ainvoke(messages))
    assert authorized == ["image"] and len(state["calls"]) == 1
    assert_reference_payload(receipts)
    wire = state["calls"][0][2]
    if protocol == "chat":
        assert [item["role"] for item in wire["messages"]] == [
            "user",
            "assistant",
            "tool",
            "tool",
            "user",
            "assistant",
            "user",
        ]
        assert [item["tool_call_id"] for item in wire["messages"][2:4]] == ["image", "policy"]
        assert wire["messages"][4]["content"][1]["type"] == "image_url"
    elif protocol == "responses":
        outputs = [item for item in wire["input"] if item.get("type") == "function_call_output"]
        assert [item["call_id"] for item in outputs] == ["image", "policy"]
        assert outputs[0]["output"][1]["type"] == "input_image"
    else:
        results = wire["messages"][2]["content"]
        assert [item["tool_use_id"] for item in results] == ["image", "policy"]
        assert results[0]["content"][1]["type"] == "image"


@pytest.mark.parametrize("protocol", ["chat", "responses", "claude"])
@pytest.mark.parametrize("order", list(permutations(("a", "b", "c"))))
@pytest.mark.parametrize("media_calls", [("a",), ("a", "b")])
def test_media_is_delivered_after_the_complete_parallel_tool_group(protocol, order, media_calls):
    from langchain_core.messages import AIMessage, ToolMessage

    from short_drama.agent.resources.graph import GraphResources
    from tests.unit.standard.agent.test_assistant_model_protocols import configured

    resolver = ResourceResolver(ObjectStore())
    messages = [
        AIMessage(
            content="",
            tool_calls=[
                {"name": "runtime__read_resource", "id": name, "args": {}} for name in order
            ],
        )
    ]
    for name in order:
        intents = (
            resolver.freeze(
                HydrationIntent(
                    resource=ResourceRef(
                        kind="image",
                        ref_id=f"image:{name}",
                        uri="minio://test/original.png",
                        source="task_attachment",
                        checksum=hashlib.sha256(png()).hexdigest(),
                    ),
                    purpose="比较图片",
                    tool_call_id=name,
                    invocation_id="turn:parallel",
                )
            )
            if name in media_calls
            else []
        )
        messages.append(
            ToolMessage(
                tool_call_id=name,
                name="runtime__read_resource",
                content=json.dumps(
                    {"hydration_intents": [item.model_dump(mode="json") for item in intents]}
                ),
            )
        )
    resources = GraphResources(None, configured("http://127.0.0.1:9", protocol), None)
    delivered, _references, _results = resources._hydrate(messages, references_only=True)
    assert [message.type for message in delivered[:4]] == ["ai", "tool", "tool", "tool"]
    assert [message.tool_call_id for message in delivered[1:4]] == list(order)
    assert all(message.type == "human" for message in delivered[4:])


@pytest.mark.parametrize(
    "provider,base", [("deepseek", "https://relay.invalid"), ("custom", "https://api.deepseek.com")]
)
def test_official_deepseek_reasoning_is_included_in_resource_projection(provider, base):
    from langchain_core.messages import AIMessage

    from short_drama.agent.resources.graph import GraphResources
    from tests.unit.standard.agent.test_assistant_model_protocols import configured

    resources = GraphResources(None, {**configured(base, "chat"), "provider": provider}, None)
    projected = resources.project_input(
        [AIMessage(content="done", additional_kwargs={"reasoning_content": "reasoning" * 1000})]
    )
    assert projected["messages"][0]["reasoning_content"] == "reasoning" * 1000


def test_plan_and_latest_image_survive_real_compaction_without_reviving_older_images():
    import asyncio

    from langchain.agents.middleware.types import ModelRequest, ModelResponse
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from langgraph.runtime import Runtime

    from short_drama.agent.resources.graph import GraphResources
    from short_drama.agent.runtime.middleware import SkillSummarizationMiddleware
    from tests.support.assistant_model import ScriptedModel
    from tests.unit.standard.agent.test_assistant_model_protocols import configured

    resources = GraphResources(
        None,
        configured("http://127.0.0.1:9", "chat"),
        lambda: pytest.fail("Compaction must project references without reading storage"),
    )
    resolver = ResourceResolver(ObjectStore())
    messages = [HumanMessage(content="原始请求", id="goal")]
    plan = HumanMessage(
        content='{"task_plan":{"revision":"2","steps":[{"title":"比较图片","status":"in_progress"}]}}',
        id="task-plan:1",
        additional_kwargs={"task_context_pinned": True, "task_context_kind": "plan"},
    )
    messages.append(plan)
    for round_id in ("old", "latest"):
        intents = resolver.freeze(
            HydrationIntent(
                resource=ResourceRef(
                    kind="image",
                    ref_id=f"image:{round_id}",
                    uri="minio://test/original.png",
                    source="task_attachment",
                    checksum=hashlib.sha256(png()).hexdigest(),
                ),
                purpose="比较图片",
                tool_call_id=round_id,
                invocation_id=f"turn:{round_id}",
            )
        )
        messages.extend(
            [
                AIMessage(
                    content="",
                    id=f"call:{round_id}",
                    tool_calls=[
                        {
                            "name": "workbench__read_image_content",
                            "id": round_id,
                            "args": {},
                        }
                    ],
                ),
                ToolMessage(
                    name="workbench__read_image_content",
                    tool_call_id=round_id,
                    id=f"result:{round_id}",
                    content=json.dumps(
                        {
                            "hydration_intents": [
                                intent.model_dump(mode="json") for intent in intents
                            ]
                        }
                    ),
                ),
            ]
        )
    # Same-ID checkpoint updates leave a newly inserted plan after the canonical goal.
    messages.remove(plan)
    messages.extend(
        [
            HumanMessage(
                content="当前目标",
                id="task-sources:1:2",
                additional_kwargs={"task_context_pinned": True},
            ),
            plan,
        ]
    )
    model = SimpleNamespace(
        model_callbacks=SimpleNamespace(
            project_input=resources.project_input,
            input_scope=resources.input_scope,
        )
    )
    summary = ScriptedModel(replies=[AIMessage(content="已读旧图")])
    request = ModelRequest(
        model=model, messages=messages, state={"messages": messages}, runtime=Runtime()
    )
    retained = []

    async def handler(actual):
        retained.extend(actual.messages)
        assert actual.messages[-1].id == "task-sources:1:2"
        projection = resources.project_input(actual.messages)
        text = json.dumps(projection)
        assert '"image_ref"' in text
        assert '"ref_id": "image:latest"' in text
        assert '"ref_id": "image:old"' not in text
        return ModelResponse(result=[AIMessage(content="已核对最新图片")])

    asyncio.run(
        SkillSummarizationMiddleware(
            model=summary,
            trigger=("messages", 4),
            keep=("messages", 2),
        ).awrap_model_call(request, handler)
    )
    assert len(summary.requests) == 1
    assert sum(message.id == plan.id for message in retained) == 1
    assert next(message for message in retained if message.id == plan.id).content == plan.content


def test_different_views_of_same_image_remain_distinct_and_ephemeral():
    from short_drama.agent.resources.resolver import image_block

    storage = ObjectStore()
    resolver = ResourceResolver(storage)
    original = ResourceRef(
        kind="image",
        ref_id="image:1",
        uri="minio://test/original.png",
        source="task_attachment",
        checksum=hashlib.sha256(png()).hexdigest(),
    )
    assert storage.reads == 0
    intents = [
        resolver.freeze_image(
            HydrationIntent(
                resource=original,
                purpose="比较细节",
                tool_call_id=f"call_{i}",
                invocation_id="turn:1",
                crop=crop,
            )
        )
        for i, crop in enumerate([(0, 0, 20, 20), (20, 20, 60, 40)])
    ]
    hydrated = [resolver.hydrate(item, protocol="claude_messages.v1") for item in intents]
    entities = [item.content for item in hydrated]
    assert entities[0] != entities[1]
    template = request_template(
        {"messages": [{"content": [image_block(item, "claude_messages.v1")]} for item in hydrated]},
        hydrated,
    )
    assert_reference_payload(template)
    assert all(entity not in json.dumps(template) for entity in entities)
    assert [item.reference.metadata["tool_call_id"] for item in hydrated] == ["call_0", "call_1"]


@pytest.mark.parametrize(
    "entity",
    [
        b"bytes",
        {"source": {"type": "base64", "data": "pixels"}},
        'arbitrary JSON {"image_url":"data:image/jpeg;base64,aW1hZ2U="}',
        {"kind": "binary", "data": "pixels"},
    ],
)
def test_all_persistence_boundaries_reject_media_entities(entity):
    with pytest.raises(WorkflowError, match="媒体实体"):
        assert_reference_payload(entity)


def test_schema_fields_named_type_are_not_mistaken_for_media_blocks():
    assert_reference_payload({"properties": {"type": {"type": "string"}}})
    assert_reference_payload({"type": ["string", "null"]})


def test_runtime_budget_allows_unlimited_cumulative_usage_but_rejects_invalid_values():
    from short_drama.agent.core import ENGINE_VERSION
    from short_drama.agent.core.events import budget_limits, initial_usage
    from short_drama.agent.gateway.contracts import AgentGatewayError
    from short_drama.agent.runtime.claims import checked_budget

    frozen = budget_limits("harness")
    assert frozen["decision_calls"] is None
    assert frozen["output_tokens"] is None
    available = SimpleNamespace(
        checkpoint={"engine": ENGINE_VERSION},
        budget=frozen,
        usage={
            **initial_usage(),
            "decision_calls": 300,
            "output_tokens": 3_000_000,
            "tool_calls": 400,
            "active_seconds": 7200,
        },
    )
    assert checked_budget(available) == frozen
    for key in ("decision_calls", "output_tokens"):
        available.budget = {**frozen, key: -1}
        with pytest.raises(AgentGatewayError, match="invalid_agent_budget"):
            checked_budget(available)


def test_skill_zip_import_keeps_scripts_inert_and_images_managed():
    archive = io.BytesIO()
    with ZipFile(archive, "w") as package:
        package.writestr(
            "SKILL.md",
            "---\nname: harness-method\ndescription: 用于资料核对\n---\n"
            "按需读取[示例图](assets/example.png)。",
        )
        package.writestr("assets/example.png", png())
    preview = parse_skill_import(archive.getvalue(), "method.zip", tool_lookup=get_spec)
    (unit,) = preview.units
    assert unit.compatible, unit.issues
    content = SkillCreate.model_validate(unit.draft.model_dump())
    (image,) = content.resources
    assert image.kind == "image" and image.encoding == "base64"
    assert image.resource_bytes() == png()
    assert base64.b64decode(image.content) == png()
    with ZipFile(archive, "a") as package:
        package.writestr("scripts/check.py", "raise RuntimeError('must never execute')")
    imported = parse_skill_import(archive.getvalue(), "method.zip", tool_lookup=get_spec)
    (unit,) = imported.units
    assert unit.compatible, unit.issues
    resources = SkillCreate.model_validate(unit.draft.model_dump()).resources
    script = next(item for item in resources if item.path == "scripts/check.py")
    assert script.kind == "script"
    assert script.resource_bytes() == b"raise RuntimeError('must never execute')"


def skill_collection(files):
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path, content in files:
            archive.writestr(path, content)
    return output.getvalue()


def test_directory_and_zip_share_ownership_limits_and_lossless_preview():
    main = (
        "\ufeff---\r\nname: method\r\ndescription: 核对资料\r\n"
        "license: MIT\r\nunknown: keep\r\n---\r\n  原文。  \r\n"
    ).encode()
    nested = b"---\nname: nested\ndescription: Nested method\n---\nBody\n"
    script = b"raise RuntimeError('must never execute')\n"
    files = [
        ("collection/README.md", b"x" * 300000),
        ("collection/unowned.bin", b"ignored"),
        ("collection/method/SKILL.md", main),
        ("collection/method/scripts/check.py", script),
        ("collection/method/assets/example.png", png()),
        ("collection/method/nested/SKILL.md", nested),
        ("collection/method/nested/references/guide.md", "嵌套资料".encode()),
    ]
    directory = parse_skill_directory(files, tool_lookup=get_spec)
    zipped = parse_skill_import(skill_collection(files), "collection.zip", tool_lookup=get_spec)
    assert directory.model_dump(exclude={"filename"}) == zipped.model_dump(exclude={"filename"})
    assert directory.filename == "collection"
    assert directory.ignored_paths == ["collection/README.md", "collection/unowned.bin"]
    assert directory.byte_size == sum(len(content) for _, content in files)
    method, child = directory.units
    assert method.compatible and child.compatible
    assert method.draft.source_markdown.encode() == main
    assert {resource.path for resource in method.draft.resources} == {
        "scripts/check.py",
        "assets/example.png",
    }
    assert method.draft.resources[0].resource_bytes() == script
    assert method.draft.resources[1].resource_bytes() == png()
    assert child.relative_root == "collection/method/nested"
    assert child.draft.resources[0].path == "references/guide.md"


@pytest.mark.parametrize("source", ["directory", "zip"])
@pytest.mark.parametrize(
    "paths",
    [
        ["collection/../escape.md"],
        ["/absolute.md"],
        ["C:/drive.md"],
        ["collection\\..\\escape.md"],
        ["README.md", "readme.md"],
        ["collection/café.md", "collection/cafe\u0301.md"],
        ["collection/a.md", "collection\\a.md"],
        ["collection/file.md", "collection/file.md/child.md"],
        ["collection//empty.md"],
    ],
    ids=[
        "traversal",
        "absolute",
        "drive",
        "backslash-traversal",
        "case",
        "nfc",
        "separators",
        "file-directory",
        "empty-part",
    ],
)
def test_import_trees_reject_unsafe_or_duplicate_paths_before_ignoring(source, paths):
    files = [
        ("collection/method/SKILL.md", b"---\nname: method\ndescription: Test\n---\nBody"),
        *((path, b"x") for path in paths),
    ]
    with pytest.raises(WorkflowError) as caught:
        if source == "directory":
            parse_skill_directory(files, tool_lookup=get_spec)
        else:
            parse_skill_import(skill_collection(files), "collection.zip", tool_lookup=get_spec)
    assert caught.value.code == "invalid_agent_skill_package"


@pytest.mark.parametrize("source", ["directory", "zip"])
@pytest.mark.parametrize(
    "limit", ["ignored-bytes", "ignored-files", "no-skill", "unsupported", "root-resource"]
)
def test_import_tree_limits_include_ignored_files_and_reject_owned_unsupported_files(source, limit):
    main = b"---\nname: method\ndescription: Test\n---\nBody"
    files = [("collection/method/SKILL.md", main)]
    if limit == "ignored-bytes":
        files.append(("collection/README.md", b"x" * (8 * 1048576)))
    elif limit == "ignored-files":
        files.extend((f"collection/{index}.txt", b"") for index in range(512))
    elif limit == "no-skill":
        files = [("collection/README.md", b"No method")]
    elif limit == "unsupported":
        files.append(("collection/method/unsupported.bin", b"x"))
    elif limit == "root-resource":
        files = [("SKILL.md", main), ("README.md", b"x" * 262145)]
    with pytest.raises(WorkflowError) as caught:
        if source == "directory":
            parse_skill_directory(files, tool_lookup=get_spec)
        else:
            parse_skill_import(skill_collection(files), "collection.zip", tool_lookup=get_spec)
    assert caught.value.code == "invalid_agent_skill_package"
    if limit == "no-skill":
        assert "SKILL.md" in caught.value.message


@pytest.mark.parametrize("limit", ["units", "unit-files", "main", "resource", "unit-bytes"])
def test_directory_import_enforces_each_unit_limit(limit):
    main = b"---\nname: method\ndescription: Test\n---\nBody"
    files = [("collection/method/SKILL.md", main)]
    if limit == "units":
        files = [(f"collection/method-{index}/SKILL.md", main) for index in range(33)]
    elif limit == "unit-files":
        files.extend((f"collection/method/{index}.txt", b"") for index in range(64))
    elif limit == "main":
        files = [("collection/method/SKILL.md", main + b"x" * 65536)]
    elif limit == "resource":
        files.append(("collection/method/large.txt", b"x" * 262145))
    elif limit == "unit-bytes":
        files.extend((f"collection/method/{index}.txt", b"x" * 262144) for index in range(4))
    with pytest.raises(WorkflowError) as caught:
        parse_skill_directory(files, tool_lookup=get_spec)
    assert caught.value.code == "invalid_agent_skill_package"


def test_directory_import_normalizes_slashes_and_keeps_root_resources():
    files = [
        ("SKILL.md", b"---\nname: root\ndescription: Test\n---\nBody"),
        ("references\\cafe\u0301.md", b"guide"),
        ("README.md", b"root resource"),
        ("child/SKILL.md", b"---\nname: child\ndescription: Test\n---\nChild"),
    ]
    preview = parse_skill_directory(files, tool_lookup=get_spec)
    assert preview.ignored_paths == []
    root, child = preview.units
    assert root.relative_root == "." and child.relative_root == "child"
    assert [resource.path for resource in root.draft.resources] == [
        "references/café.md",
        "README.md",
    ]


def test_skill_collection_owns_each_relative_tree_and_preserves_source():
    files = []
    for index in range(12):
        root = f"bundle/skills/method-{index}"
        source = (
            f"\ufeff---\r\nname: method-{index}\r\ndescription: 用于核对\r\n"
            "license: MIT\r\nunknown-field: {keep: true}\r\n---\r\n\r\n"
            "  按原文执行。  \r\n"
        )
        files.extend([(f"{root}/SKILL.md", source), (f"{root}/LICENSE", "许可原文\r\n")])
        if index == 0:
            files.append(
                (f"{root}/scripts/check.py", "pattern = r'[x](\\d{1,3})'\n" + "x" * 200000)
            )
            files.extend(
                (f"{root}/references/{item}.jsonl", '{"text":"值"}\n') for item in range(30)
            )
            files.extend(
                [
                    (f"{root}/assets/view.html", "<script>throw 1</script>"),
                    (f"{root}/assets/view.css", "body { display: none; }"),
                    (f"{root}/assets/example.tsx", "export const x = <p>safe text</p>;"),
                ]
            )
    preview = parse_skill_import(skill_collection(files), "collection.zip", tool_lookup=get_spec)
    assert len(preview.units) == 12
    for index, unit in enumerate(preview.units):
        assert unit.relative_root == f"bundle/skills/method-{index}"
        assert unit.compatible, unit.issues
        content = SkillCreate.model_validate(unit.draft.model_dump())
        assert content.source_markdown == dict(files)[f"{unit.relative_root}/SKILL.md"]
        assert all(not resource.path.startswith("bundle/") for resource in content.resources)
        assert len(content.resources) == (35 if index == 0 else 1)
    single = parse_skill_import(files[0][1].encode(), "SKILL.md", tool_lookup=get_spec)
    assert len(single.units) == 1 and single.units[0].relative_root == "."
    assert single.units[0].draft.source_markdown == files[0][1]


@pytest.mark.parametrize(
    "violation",
    [
        "traversal",
        "duplicate",
        "symlink",
        "units",
        "files",
        "resource",
        "main",
        "unit_bytes",
        "collection_bytes",
        "upload",
    ],
)
def test_skill_collection_rejects_unsafe_or_oversized_archives(violation):
    main = "---\nname: method\ndescription: test\n---\nMethod\n"
    files = [("method/SKILL.md", main)]
    if violation == "traversal":
        files.append(("method/../escape.txt", "unsafe"))
    elif violation == "duplicate":
        files += [("method/a.txt", "a"), ("method/A.txt", "b")]
    elif violation == "symlink":
        link = ZipInfo("method/link.txt")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        files.append((link, "target"))
    elif violation == "units":
        files = [(f"method-{index}/SKILL.md", main) for index in range(33)]
    elif violation == "files":
        files += [(f"method/{index}.txt", "x") for index in range(64)]
    elif violation == "resource":
        files.append(("method/a.txt", "x" * (262144 + 1)))
    elif violation == "main":
        files = [("method/SKILL.md", main + "x" * 65536)]
    elif violation == "unit_bytes":
        files += [(f"method/{index}.txt", "x" * 262144) for index in range(4)]
    elif violation == "collection_bytes":
        files = [(f"unit-{index}/SKILL.md", main) for index in range(10)]
        files += [
            (f"unit-{index}/{file}.txt", "x" * 230000) for index in range(10) for file in range(4)
        ]
    data = b"x" * (8 * 1048576 + 1) if violation == "upload" else skill_collection(files)
    with pytest.raises(WorkflowError) as error:
        parse_skill_import(data, "unsafe.zip", tool_lookup=get_spec)
    assert error.value.code == "invalid_agent_skill_package"


def test_skill_collection_reports_invalid_unit_at_its_source_path():
    data = skill_collection(
        [
            ("valid/SKILL.md", "---\nname: valid\ndescription: test\n---\nMethod\n"),
            ("invalid/SKILL.md", "Missing required metadata"),
        ]
    )
    preview = parse_skill_import(data, "collection.zip", tool_lookup=get_spec)
    valid, invalid = preview.units
    assert valid.draft is not None and valid.compatible
    assert invalid.relative_root == "invalid" and invalid.draft is None
    assert invalid.issues and not invalid.compatible


@pytest.mark.parametrize("kind,visual_only", [("audio", False), ("video", False), ("video", True)])
def test_local_media_progression_freezes_frames_and_audio_without_persistent_entities(
    tmp_path, kind, visual_only
):
    from short_drama.core.config import Settings
    from short_drama.service.media.processing.render_tools import executable

    settings = Settings()
    target = tmp_path / ("clip.mp4" if kind == "video" else "voice.wav")
    command = [executable(settings.render_ffmpeg_path), "-nostdin", "-v", "error"]
    if kind == "video":
        command += ["-f", "lavfi", "-i", "color=c=blue:s=64x40:r=2"]
    command += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000", "-t", "1"]
    if kind == "video":
        command += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]
    subprocess.run(command + [str(target)], check=True, capture_output=True, timeout=30)
    data = target.read_bytes()
    storage = ObjectStore()
    uri = f"minio://test/{target.name}"
    storage.objects[uri] = data
    reference = ResourceRef(
        kind=kind,
        ref_id="attachment:media",
        uri=uri,
        source="task_attachment",
        checksum=hashlib.sha256(data).hexdigest(),
    )
    resolver = ResourceResolver(storage, settings)
    intents = resolver.freeze(
        HydrationIntent(
            resource=reference,
            purpose="根据实际画面和声音核对节奏",
            tool_call_id="media_read",
            invocation_id="turn:42",
            video_audio="visual_only" if visual_only else "include",
        )
    )
    assert [item.resource.kind for item in intents] == (
        ["image"] if visual_only else ["image", "audio"] if kind == "video" else ["audio"]
    )
    assert_reference_payload([item.model_dump(mode="json") for item in intents])
    if kind == "video":
        assert "采样时间" in intents[0].resource.metadata["caption"]
    hydrated = [resolver.hydrate(item, protocol="openai_chat.v1") for item in intents]
    from short_drama.agent.resources.resolver import image_block

    template = request_template(
        [image_block(item, "openai_chat.v1") for item in hydrated], hydrated
    )
    assert_reference_payload(template)
    assert all(item.content not in json.dumps(template) for item in hydrated)
    for intent in intents:
        if intent.resource.kind == "audio":
            with pytest.raises(WorkflowError, match="音频理解"):
                resolver.hydrate(intent, protocol="claude_messages.v1")
