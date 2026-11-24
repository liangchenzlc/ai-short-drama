"""Prove the frozen Skill body was in the model turn that produced a write."""

import hashlib
import json

from short_drama.agent.skill.progressive import exact_skills


def required_skills(run, selected, names):
    frozen = {item["id"]: item for item in run.config_snapshot.get("skill_catalog", [])}
    required = {item["id"]: item for item in selected}
    frozen.update(required)
    unresolved = []
    for name in names:
        matches = exact_skills(frozen.values(), name)
        if len(matches) != 1:
            unresolved.append(f"必用 Skill 无法唯一定位：{name}")
        else:
            required.update(matches)
    return required, unresolved


def _results(turn):
    if turn is None or turn.status != "succeeded":
        return
    for request in turn.request_messages:
        body = request["body"]
        for message in body.get("messages", body.get("input", [])):
            if message.get("role") == "tool":
                yield message.get("content")
            elif message.get("type") == "function_call_output":
                yield message.get("output")
            elif isinstance(message.get("content"), list):
                for block in message["content"]:
                    if block.get("type") == "tool_result":
                        content = block.get("content")
                        if isinstance(content, list):
                            yield from (
                                part.get("text") for part in content if part.get("type") == "text"
                            )
                        else:
                            yield content


def skill_delivery(turn, run, scope_id, required, activations):
    if not required or turn is None or (turn.run_id, turn.scope_id) != (run.id, scope_id):
        return {}
    active = {
        item["body_operation_id"]: item
        for item in activations
        if item.get("active")
        and item.get("scope_id") == str(scope_id)
        and item["skill"]["id"] in required
    }
    proofs = {}
    for text in _results(turn):
        if not isinstance(text, str):
            continue
        try:
            result = json.loads(text)
        except ValueError:
            continue
        if not isinstance(result, dict) or not isinstance(result.get("instructions"), str):
            continue
        activation = active.get(result.get("body_operation_id"))
        if activation is None or result.get("skill_ref") != activation["reference"]:
            continue
        skill = activation["skill"]
        wanted = required[skill["id"]]
        checksum = hashlib.sha256(result["instructions"].encode()).hexdigest()
        if (
            str(skill["content_version"]) == str(wanted["content_version"])
            and skill["package_checksum"] == wanted["package_checksum"]
            and checksum == activation["reference"]["metadata"]["body_checksum"]
        ):
            proofs[skill["id"]] = {
                "skill_id": skill["id"],
                "content_version": str(skill["content_version"]),
                "body_checksum": checksum,
                "body_operation_id": activation["body_operation_id"],
                "turn_id": str(turn.id),
            }
    return proofs
