"""Four-tier model capacity resolution, probe parsing, decoupled output budgets and compaction."""

import pytest

from short_drama.agent.context.budget import OUTPUT_BUDGET_RESERVE, provider_budget
from short_drama.agent.context.capabilities import (
    budget_output_reserve,
    compaction_keep_tokens,
    compaction_trigger_tokens,
    context_profile,
    request_output_tokens,
)
from short_drama.agent.context.model_catalog import parse_probed_model_limits
from short_drama.agent.gateway.contracts import AgentGatewayError
from short_drama.agent.gateway.requests import project_request


@pytest.mark.parametrize(
    "error",
    [
        ValueError("unrelated"),
        TypeError("Model selected invalid tools: ['x']"),
        ValueError("Model selected malformed response"),
    ],
)
def test_model_retry_predicate_rejects_unrelated_failures(error):
    from short_drama.agent.runtime.model_retry import retryable_model_output

    assert retryable_model_output(error) is False


def test_four_tier_capacity_resolution_and_identity_binding():
    base = {
        "row_version": 2,
        "model_key": "custom-unlisted",
        "base_url": "https://proxy.example.test/v1",
        "credential_identity": "hash",
    }
    # Tier 4: platform_default (200K / 32K)
    assert context_profile(base) == {
        "context_window_tokens": 200_000,
        "context_window_evidence": "platform_default",
        "max_output_tokens": 32_768,
        "output_capacity_evidence": "platform_default",
    }

    # Tier 2: probed from /models
    probed = {
        **base,
        "capability_cache": {
            "agent": {
                **base,
                "probed_context_window_tokens": 512_000,
                "probed_max_output_tokens": 65_536,
            }
        },
    }
    assert context_profile(probed) == {
        "context_window_tokens": 512_000,
        "context_window_evidence": "probed",
        "max_output_tokens": 65_536,
        "output_capacity_evidence": "probed",
    }

    # Tier 1: declared overrides probed
    declared = {
        **base,
        "capability_cache": {
            "agent": probed["capability_cache"]["agent"],
            "agent_inputs": {
                **base,
                "context_window_tokens": 1_048_576,
                "max_output_tokens": 16_384,
            },
        },
    }
    assert context_profile(declared) == {
        "context_window_tokens": 1_048_576,
        "context_window_evidence": "declared",
        "max_output_tokens": 16_384,
        "output_capacity_evidence": "declared",
    }

    # Identity mismatch invalidates both declared and probed
    stale = {**declared, "row_version": 3}
    assert context_profile(stale)["context_window_tokens"] == 200_000
    assert context_profile(stale)["context_window_evidence"] == "platform_default"

    with pytest.raises(AgentGatewayError, match="agent_context_budget_exhausted"):
        provider_budget({"text": "a" * 90000}, 8192, context_window=16384)


@pytest.mark.parametrize(
    "model_key, base_url, expected_window, expected_output",
    [
        ("gpt-6.1-sol", "https://sub2.de5.net", 1_000_000, 65_536),
        ("openai/gpt-4.1-mini", "https://openrouter.ai/api/v1", 1_047_576, 32_768),
        ("gemini-2.5-pro", "https://proxy.example.test/v1", 1_048_576, 65_536),
        ("deepseek-flash", "https://api.deepseek.com/v1", 1_000_000, 393_216),
        ("deepseek-v4-pro", "https://proxy.example.test/v1", 1_000_000, 65_536),
        ("deepseek-chat", "https://api.deepseek.com/v1", 131_072, 8_192),
        ("claude-sonnet-4-20250514", "https://api.anthropic.com", 200_000, 64_000),
        ("claude-sonnet-4-1m", "https://api.anthropic.com", 1_000_000, 64_000),
        ("gpt-5.1", "https://api.openai.com/v1", 400_000, 128_000),
    ],
)
def test_catalog_models_resolve_known_capacities(
    model_key, base_url, expected_window, expected_output
):
    profile = context_profile({"base_url": base_url, "model_key": model_key})
    assert profile == {
        "context_window_tokens": expected_window,
        "context_window_evidence": "catalog",
        "max_output_tokens": expected_output,
        "output_capacity_evidence": "catalog",
    }


def test_parse_probed_model_limits_handles_multiple_gateway_schemas():
    # OpenRouter / OneAPI style
    assert parse_probed_model_limits(
        {
            "data": [
                {
                    "id": "openai/gpt-6.1-sol",
                    "context_length": 1_000_000,
                    "max_output_tokens": 65536,
                }
            ]
        },
        "gpt-6.1-sol",
    ) == (1_000_000, 65_536)
    # vLLM style
    assert parse_probed_model_limits(
        {"data": [{"id": "my-qwen", "max_model_len": 131_072}]},
        "my-qwen",
    ) == (131_072, None)
    # Gemini style
    assert parse_probed_model_limits(
        {
            "models": [
                {
                    "name": "models/gemini-2.5-pro",
                    "inputTokenLimit": 1_048_576,
                    "outputTokenLimit": 65536,
                }
            ]
        },
        "gemini-2.5-pro",
    ) == (1_048_576, 65_536)
    # Standard OpenAI /v1/models without window metadata
    assert parse_probed_model_limits(
        {"data": [{"id": "gpt-6.1-sol", "object": "model", "owned_by": "openai"}]},
        "gpt-6.1-sol",
    ) == (None, None)


def test_request_output_tokens_uncaps_openai_assistant_and_caps_helpers():
    openai_snapshot = {
        "service_type": "text",
        "base_url": "https://sub2.de5.net",
        "model_key": "gpt-6.1-sol",
        "provider": "OpenAI",
        "runtime_profile": {"api_format": "auto", "protocol": "auto"},
    }
    claude_snapshot = {
        "service_type": "text",
        "base_url": "https://api.anthropic.com",
        "model_key": "claude-sonnet-4",
        "provider": "Anthropic",
        "runtime_profile": {"api_format": "claude", "protocol": "messages"},
    }
    assert request_output_tokens(openai_snapshot, "assistant") is None
    assert request_output_tokens(openai_snapshot, "assistant", requested=256) == 256
    assert request_output_tokens(openai_snapshot, "summarization") == 2_048
    assert request_output_tokens(openai_snapshot, "conversation_title") == 1_024
    assert budget_output_reserve(openai_snapshot, "assistant") == OUTPUT_BUDGET_RESERVE
    assert budget_output_reserve(openai_snapshot, "summarization") == 2_048

    # Claude protocol must always receive an explicit max_tokens
    assert request_output_tokens(claude_snapshot, "assistant") == 64_000

    # Wire projection omits max_completion_tokens on OpenAI assistant, keeps max_tokens on Claude
    from langchain_core.messages import HumanMessage

    openai_body = project_request(openai_snapshot, [HumanMessage(content="hi")], source="assistant")
    assert "max_completion_tokens" not in openai_body and "max_tokens" not in openai_body

    summary_body = project_request(
        openai_snapshot, [HumanMessage(content="hi")], source="summarization"
    )
    assert summary_body.get("max_completion_tokens", summary_body.get("max_tokens")) == 2_048

    claude_body = project_request(claude_snapshot, [HumanMessage(content="hi")], source="assistant")
    assert claude_body["max_tokens"] == 64_000


def test_small_window_budget_reserve_leaves_room_for_input():
    snapshot = {
        "capability_cache": {
            "agent_inputs": {
                "context_window_tokens": 16_384,
                "max_output_tokens": 16_384,
            }
        }
    }
    reserve = budget_output_reserve(snapshot, "assistant")
    assert (
        provider_budget({"text": "你好"}, reserve, context_window=16_384)["input_limit_tokens"]
        >= 1024
    )


def test_compaction_thresholds_cap_1m_at_400k_and_use_85pct_for_smaller_windows():
    # 1M window soft-capped at 400K (Claude Code aligned), keep capped at 80K
    assert compaction_trigger_tokens(fixed=16_000, limit=977_000) == 400_000
    assert compaction_keep_tokens(fixed=16_000, limit=977_000) == 16_000 + 80_000
    # 200K window uses 85% trigger
    assert compaction_trigger_tokens(fixed=16_000, limit=177_000) == 16_000 + int(161_000 * 0.85)
    assert compaction_keep_tokens(fixed=16_000, limit=177_000) == 16_000 + int(161_000 * 0.22)
    # 128K window uses 85% trigger and 24K keep floor
    assert compaction_trigger_tokens(fixed=16_000, limit=105_000) == 16_000 + int(89_000 * 0.85)
    assert compaction_keep_tokens(fixed=16_000, limit=105_000) == 16_000 + 24_000


def test_prefix_and_tail_pinned_context_ordering():
    from langchain_core.messages import AIMessage, HumanMessage

    from short_drama.agent.runtime.middleware import _pinned_context, _prefix_pinned_context

    messages = [
        HumanMessage(
            content="summary",
            id="conversation-summary:1",
            additional_kwargs={"context_prefix_pinned": True},
        ),
        HumanMessage(
            content="sources",
            id="task-sources:1:1",
            additional_kwargs={"task_context_pinned": True},
        ),
        HumanMessage(content="turn", id="u1"),
        AIMessage(content="reply", id="a1"),
        HumanMessage(
            content="core",
            id="core-memory:9",
            additional_kwargs={"context_prefix_pinned": True},
        ),
        HumanMessage(
            content="plan",
            id="task-plan:1",
            additional_kwargs={"task_context_pinned": True},
        ),
    ]
    ordered = [
        *_prefix_pinned_context(messages),
        *[
            m
            for m in messages
            if not m.additional_kwargs.get("context_prefix_pinned")
            and not m.additional_kwargs.get("task_context_pinned")
        ],
        *_pinned_context(messages),
    ]
    assert [m.id for m in ordered] == [
        "core-memory:9",
        "conversation-summary:1",
        "u1",
        "a1",
        "task-plan:1",
        "task-sources:1:1",
    ]


def test_provider_failure_code_classifies_context_length_exceeded():
    import json

    from short_drama.agent.gateway.contracts import provider_failure_code

    for body in (
        {
            "error": {
                "code": "context_length_exceeded",
                "message": "maximum context length is 128000",
            }
        },
        {
            "error": {
                "type": "invalid_request_error",
                "message": "prompt is too long: 210000 tokens",
            }
        },
        {"error": {"message": "Input is too long for requested model."}},
    ):
        assert (
            provider_failure_code(400, json.dumps(body).encode("utf-8"))
            == "agent_provider_context_exceeded"
        )


def test_schema_and_skill_payload_slimming_and_sibling_folding():
    import json

    from langchain_core.messages import AIMessage, ToolMessage

    from short_drama.agent.runtime.middleware import _pinned_pairs
    from short_drama.agent.tools.contracts import compact_json_schema
    from short_drama.agent.tools.runtime import _compact_skill_message_payload

    schema = {
        "title": "Root",
        "type": "object",
        "properties": {
            "x": {
                "title": "X",
                "anyOf": [{"type": "string"}, {"type": "null"}],
                "default": None,
            }
        },
    }
    compacted = compact_json_schema(schema)
    assert "title" not in compacted
    assert "title" not in compacted["properties"]["x"]
    assert "default" not in compacted["properties"]["x"]

    slim = _compact_skill_message_payload(
        {
            "activation_id": "1",
            "instructions": "正文",
            "activation_record": {"huge": "x" * 1000},
            "activation_updates": [{"huge": "x" * 1000}],
            "resources": [
                {
                    "path": "references/a.md",
                    "kind": "reference",
                    "byte_size": 1234,
                    "checksum_sha256": "abc",
                    "object_name": "bucket/key",
                }
            ],
        }
    )
    assert "activation_record" not in slim and "activation_updates" not in slim
    assert slim["resources"] == [
        {"path": "references/a.md", "kind": "reference", "byte_size": 1234}
    ]

    ai_load = AIMessage(
        content="",
        id="ai-1",
        tool_calls=[
            {"id": "c-skill", "name": "runtime__load_skill", "args": {}},
            {"id": "c-sib", "name": "runtime__describe_creation_target", "args": {}},
        ],
    )
    skill_msg = ToolMessage(
        content=json.dumps({"body_operation_id": "op-1", "instructions": "方法正文"}),
        name="runtime__load_skill",
        id="tm-skill",
        tool_call_id="c-skill",
    )
    sib_msg = ToolMessage(
        content=json.dumps({"models": ["m"] * 500}),
        name="runtime__describe_creation_target",
        id="tm-sib",
        tool_call_id="c-sib",
    )
    later_ai = AIMessage(content="下一步", id="ai-2")
    pinned = _pinned_pairs(
        [ai_load, skill_msg, sib_msg, later_ai],
        [{"active": True, "body_operation_id": "op-1"}],
    )
    pinned_by_id = {m.id: m for m in pinned}
    assert pinned_by_id["tm-skill"].content == skill_msg.content
    assert json.loads(pinned_by_id["tm-sib"].content)["tool_result_compacted"] is True
