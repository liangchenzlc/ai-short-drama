"""Bounded helper input for the official summarization middleware's public callback."""

import asyncio
from uuid import uuid4

from langchain.agents.middleware.summarization import DEFAULT_SUMMARY_PROMPT
from langchain_core.messages import HumanMessage
from langchain_core.messages.utils import convert_to_openai_messages, get_buffer_string

from short_drama.agent.context.budget import (
    SAFETY_TOKENS,
    estimate_input_tokens,
    input_limit,
    wire_tool_counts,
)
from short_drama.agent.context.capabilities import context_profile, request_output_tokens
from short_drama.agent.gateway.contracts import AgentGatewayError
from short_drama.agent.gateway.requests import project_model_input
from short_drama.agent.runtime.model_ledger import RunModelLedger


class BoundedSummary:
    def __init__(self, model, *, context=None):
        self.model = model
        self.calls = 0
        self.context = context

    async def summarize(self, messages, config):
        if self.context is None:
            return await self._summarize(messages, config)
        ledger, call_id = RunModelLedger(self.context), f"summary:{uuid4().hex}"
        previous = await asyncio.to_thread(ledger.recovery_state, "context_compaction", call_id)
        try:
            return await self._summarize(messages, config)
        finally:
            await asyncio.to_thread(
                ledger.recovery_state,
                previous["kind"] if previous else None,
                previous["model_call_id"] if previous else None,
                expected_call_id=call_id,
            )

    async def _summarize(self, messages, config):
        source = get_buffer_string(messages, format="xml")
        snapshot = getattr(self.model, "snapshot", {})
        callbacks = getattr(self.model, "model_callbacks", None)
        output = request_output_tokens(
            snapshot, "summarization", getattr(callbacks, "max_output_tokens", None)
        )
        window = context_profile(snapshot)["context_window_tokens"]
        limit = input_limit(output, context_window=window)
        summary, offset = "", 0

        def prompt(fragment):
            value = (
                f"<previous_summary>\n{summary}\n</previous_summary>\n"
                f'<history_fragment offset="{offset}" total_chars="{len(source)}">\n'
                f"{fragment}\n"
                f"</history_fragment>"
            )
            return (
                DEFAULT_SUMMARY_PROMPT.replace(
                    "<messages>",
                    "<progressive_summary>Merge the previous summary with this consecutive "
                    "history fragment into a concise, high-density structured brief "
                    "(target <= 1500 chars; no prose padding). Preserve: (1) confirmed user "
                    "goals, style/direction answers and latest corrections (do not re-ask); "
                    "(2) active Skill identities and exact list of already-read resource "
                    "paths + read cursors (do not re-read finished docs); (3) saved "
                    "business/canvas entity IDs, revisions, operation_ids and "
                    "generation_ids; (4) unfinished steps and immediate next action. Do not "
                    "claim omitted content was read.</progressive_summary>\n<messages>",
                )
                .format(messages=value)
                .rstrip()
            )

        def count_exact(fragment):
            return estimate_input_tokens(
                project_model_input(
                    self.model,
                    [HumanMessage(content=prompt(fragment))],
                    source="summarization",
                    output_tokens=output,
                ),
                references=True,
            )

        # 另留一份平台安全余量吸收三种SDK的格式字段；最终仍由真实body的guard校验。
        helper_limit = limit - SAFETY_TOKENS
        while offset < len(source):
            base_tokens = count_exact("")
            left, right = offset, len(source)
            while left < right:
                middle = (left + right + 1) // 2
                fragment = source[offset:middle]
                estimated = base_tokens + (len(fragment.encode("utf-8")) + 2) // 3
                if estimated <= helper_limit:
                    left = middle
                else:
                    right = middle - 1
            while left > offset and count_exact(source[offset:left]) > helper_limit:
                # 极少数含大量转义字符的分片在 SDK JSON 编码后略微超出快速估算，按真实编码收紧边界。
                overflow = count_exact(source[offset:left]) - helper_limit
                left = max(offset, left - max(1, overflow * 2))
            if left == offset:
                raise AgentGatewayError(
                    "agent_context_budget_exhausted",
                    context_budget={
                        "phase": "helper",
                        "source": "summarization",
                        "context_window_tokens": window,
                        "reserved_output_tokens": output,
                        "input_limit_tokens": limit,
                        "helper_input_limit_tokens": helper_limit,
                        "estimated_input_tokens": count_exact(source[offset : offset + 1]),
                        "fixed_estimated_input_tokens": base_tokens,
                        "fixed_kind": "helper_prompt_and_prior_summary",
                        "message_count": len(messages),
                        **wire_tool_counts(convert_to_openai_messages(messages)),
                        "covered_characters": offset,
                        "total_characters": len(source),
                    },
                )
            response = await self.model.ainvoke(
                [HumanMessage(content=prompt(source[offset:left]))], config=config
            )
            self.calls += 1
            next_summary = response.text.strip()
            if not next_summary:
                raise AgentGatewayError("agent_summary_empty", requests=self.calls)
            summary, offset = next_summary, left
        return summary
