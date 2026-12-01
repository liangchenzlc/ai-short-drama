"""Private decision models and explicit, version-bound tool protocol probes."""

import asyncio
from copy import deepcopy
from dataclasses import asdict
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import select

from short_drama.agent.context.capabilities import input_capabilities
from short_drama.agent.gateway.contracts import AgentGatewayError
from short_drama.agent.gateway.inputs import select_protocol
from short_drama.agent.gateway.langchain import FRAMEWORK_VERSION, LangChainGateway
from short_drama.ai.gateway.canvas_credentials import CanvasCredentials
from short_drama.ai.model_identity import model_credential_identity
from short_drama.core.crypto import KeyCipher
from short_drama.core.exceptions import (
    BusinessError,
    ConfigurationError,
    Conflict,
    NotFound,
    WorkflowError,
)
from short_drama.core.identity import SessionActorContext, require_actor, require_session_actor
from short_drama.domain import AIModelConfig, UserModelPreference
from short_drama.domain.identity.accounts.user import User, UserSession
from short_drama.schemas.assistant.context.context import ModelInputsPatch
from short_drama.schemas.assistant.operations.runtime import (
    AgentModelRead,
    AgentModelsRead,
    ModelVerify,
)
from short_drama.schemas.base import parse_identifier
from short_drama.service.ai_config.management.runtime import decrypt_runtime_credentials
from short_drama.service.base import BaseService, utcnow


def model_snapshot(row):
    return {
        "id": str(row.id),
        "name": row.name,
        "row_version": row.row_version,
        "service_type": row.service_type,
        "model_key": row.model_key,
        "provider": row.provider,
        "base_url": row.base_url,
        "capability_cache": deepcopy(row.capability_cache),
        "credential_cipher": row.apikey,
        "credential_identity": model_credential_identity(row),
        "runtime_profile": deepcopy(getattr(row, "runtime_profile", None)),
        "runtime_credentials_cipher": getattr(row, "runtime_credentials_cipher", None),
    }


def reviewer_snapshot(session, owner_user_id, executor_snapshot, mode="auto"):
    """Prefer a different text model for review; fall back to a marked downgrade."""
    if mode != "same_model":
        from sqlalchemy import select as _select

        rows = session.scalars(
            _select(AIModelConfig)
            .where(
                AIModelConfig.owner_user_id == owner_user_id,
                AIModelConfig.service_type == "text",
                AIModelConfig.enabled == 1,
                AIModelConfig.is_deleted == 0,
            )
            .order_by(AIModelConfig.is_default.desc(), AIModelConfig.id)
        ).all()
        for row in rows:
            if row.model_key == executor_snapshot.get(
                "model_key"
            ) and row.base_url == executor_snapshot.get("base_url"):
                continue
            candidate = model_snapshot(row)
            try:
                from short_drama.agent.gateway.inputs import select_protocol

                select_protocol(candidate)
            except Exception:
                # A reviewer that cannot run the tool protocol would fail the task.
                continue
            return candidate, False
    return dict(executor_snapshot), True


def model_credentials(snapshot, key):
    encrypted = snapshot.get("credential_cipher")
    extension = snapshot.get("runtime_credentials_cipher")
    if not encrypted and not extension:
        return ""
    try:
        cipher = KeyCipher(key.get_secret_value() if hasattr(key, "get_secret_value") else key)
        credential = cipher.decrypt(encrypted) if encrypted else ""
        if not extension:
            return credential
        values = decrypt_runtime_credentials(
            SimpleNamespace(runtime_credentials_cipher=extension), cipher
        )
        return CanvasCredentials(
            apiKey=credential,
            headers=[{"name": name, "value": value} for name, value in values["headers"].items()],
        )
    except (ValueError, ValidationError, ConfigurationError):
        raise AgentGatewayError("agent_credential_unavailable") from None


def capability_evidence(row):
    evidence = (row.capability_cache or {}).get("agent") or {}
    valid = (
        evidence.get("row_version") == row.row_version
        and evidence.get("credential_identity") == model_credential_identity(row)
        and evidence.get("model_key") == row.model_key
        and evidence.get("base_url") == row.base_url
        and evidence.get("framework_version") == FRAMEWORK_VERSION
    )
    return evidence if valid else {}


def read_model(row, preferred_id=None):
    evidence = capability_evidence(row)
    try:
        protocol = select_protocol(model_snapshot(row))
    except Exception:
        protocol = None
    verified = bool(
        protocol and evidence.get("tool_calling") and evidence.get("tool_result_continuation")
    )
    return AgentModelRead(
        id=row.id,
        connection_id=row.connection_id,
        connection_name=row.connection.display_name,
        name=row.name,
        model_key=row.model_key,
        row_version=row.row_version,
        protocol=protocol,
        tool_calling=bool(evidence.get("tool_calling")),
        tool_result_continuation=bool(evidence.get("tool_result_continuation")),
        streaming=evidence.get("streaming", "not_tested"),
        verified=verified,
        preferred=row.id == preferred_id,
        input_capabilities=input_capabilities(model_snapshot(row)),
    )


class AgentModelService(BaseService):
    model = AIModelConfig

    def __init__(self, session, settings, gateway=None):
        super().__init__(session)
        self.settings = settings
        self.gateway = gateway or LangChainGateway(settings)

    def _actor(self):
        actor = require_actor(self.session)
        if not self.settings.agent_enabled:
            raise WorkflowError("agent_disabled", "Agent 模式尚未启用", 503)
        return actor

    def available(self, identifier, *, lock=False):
        actor = self._actor()
        stmt = select(AIModelConfig).where(
            AIModelConfig.id == parse_identifier(identifier),
            AIModelConfig.owner_user_id == actor.user_id,
            AIModelConfig.service_type == "text",
            AIModelConfig.enabled == 1,
            AIModelConfig.is_deleted == 0,
        )
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        row = self.session.scalar(stmt)
        if row is None:
            raise NotFound("Decision model does not exist")
        return row

    def preferred_id(self):
        actor = self._actor()
        return self.session.scalar(
            select(UserModelPreference.config_id).where(
                UserModelPreference.user_id == actor.user_id,
                UserModelPreference.context_key == "agent:decision",
            )
        )

    def select_model(self, identifier=None, *, lock=True):
        actor = self._actor()
        if identifier is None:
            identifier = self.preferred_id()
        if identifier is None:
            identifier = self.session.scalar(
                select(AIModelConfig.id)
                .where(
                    AIModelConfig.owner_user_id == actor.user_id,
                    AIModelConfig.service_type == "text",
                    AIModelConfig.enabled == 1,
                    AIModelConfig.is_deleted == 0,
                    AIModelConfig.is_default == 1,
                )
                .limit(1)
            )
        if identifier is None:
            raise WorkflowError("agent_model_required", "请先配置用于 Agent 决策的文本模型", 422)
        try:
            return self.available(identifier, lock=lock)
        except NotFound:
            raise WorkflowError(
                "agent_model_unavailable", "文本模型已不可用，请选择其他模型后发送", 422
            ) from None

    def list_models(self):
        actor = self._actor()
        with self._transaction():
            preferred = self.preferred_id()
            rows = self.session.scalars(
                select(AIModelConfig)
                .where(
                    AIModelConfig.owner_user_id == actor.user_id,
                    AIModelConfig.service_type == "text",
                    AIModelConfig.enabled == 1,
                    AIModelConfig.is_deleted == 0,
                )
                .order_by(AIModelConfig.is_default.desc(), AIModelConfig.id)
            ).all()
            items = [read_model(row, preferred) for row in rows]
            return AgentModelsRead(
                items=items,
                preferred_id=preferred if any(row.id == preferred for row in rows) else None,
            )

    def patch_inputs(self, identifier, payload):
        values = self._payload(ModelInputsPatch, payload)
        with self._transaction():
            row = self.available(identifier, lock=True)
            if row.row_version != values["row_version"]:
                raise Conflict("模型配置已更新，请重新载入")
            if values["audio"] and read_model(row).protocol != "openai_chat.v1":
                raise WorkflowError(
                    "agent_audio_input_unsupported", "Responses 协议不支持音频输入", 422
                )
            cache = deepcopy(row.capability_cache or {})
            previous_inputs = cache.get("agent_inputs") or {}
            same_identity = all(
                previous_inputs.get(key) == model_snapshot(row).get(key)
                for key in ("row_version", "model_key", "base_url", "credential_identity")
            )
            window = (
                values.get("context_window_tokens")
                if "context_window_tokens" in values
                else (previous_inputs.get("context_window_tokens") if same_identity else None)
            )
            output = (
                values.get("max_output_tokens")
                if "max_output_tokens" in values
                else (previous_inputs.get("max_output_tokens") if same_identity else None)
            )
            evidence = capability_evidence(row)
            row.row_version += 1
            if evidence:
                cache["agent"] = {**evidence, "row_version": row.row_version}
            cache["agent_inputs"] = {
                "image": values["image"],
                "audio": values["audio"],
                "context_window_tokens": window,
                "max_output_tokens": output,
                "row_version": row.row_version,
                "model_key": row.model_key,
                "base_url": row.base_url,
                "credential_identity": model_credential_identity(row),
            }
            row.capability_cache = cache
            return read_model(row, self.preferred_id())

    def _probe_identity(self, actor, *, require_session=False):
        if require_session:
            actor = require_session_actor(actor)
        if not self.settings.agent_enabled:
            raise WorkflowError("agent_disabled", "Agent 模式尚未启用", 503)
        user = self.session.scalar(
            select(User)
            .where(User.id == actor.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        login = (
            self.session.scalar(
                select(UserSession)
                .where(UserSession.id == actor.session_id, UserSession.user_id == actor.user_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if isinstance(actor, SessionActorContext)
            else None
        )
        if (
            user is None
            or user.status != "active"
            or not user.email_verified_at
            or (require_session and login is None)
            or (login is not None and (login.revoked_at or login.expires_at <= utcnow()))
        ):
            raise WorkflowError("authentication_required", "Please sign in", 401)
        return login is not None

    @staticmethod
    def _same_probe_model(row, snapshot):
        return (
            row is not None
            and all(
                getattr(row, field) == snapshot[field]
                for field in ("row_version", "model_key", "base_url", "provider", "service_type")
            )
            and row.apikey == snapshot["credential_cipher"]
            and model_credential_identity(row) == snapshot["credential_identity"]
            and getattr(row, "runtime_profile", None) == snapshot.get("runtime_profile")
            and row.enabled == 1
            and not row.is_deleted
        )

    def verify(self, identifier, payload):
        """Exactly two segments at most. No locks/transactions during remote I/O."""
        expected = self._payload(ModelVerify, payload)["row_version"]
        token = uuid4().hex
        actor = self._actor()
        admitted, admission_failure = 0, None
        with self._transaction():
            require_session = self._probe_identity(actor)
            row = self.available(identifier, lock=True)
            if row.row_version != expected:
                raise Conflict("Model configuration changed; reload before checking")
            cache = deepcopy(row.capability_cache or {})
            probe = cache.get("agent_probe") or {}
            if (
                probe.get("state") == "running"
                and probe.get("row_version") == row.row_version
                and probe.get("until", "") > utcnow().isoformat()
            ):
                raise Conflict("Agent capability check is already running")
            cache["agent_probe"] = {
                "token": token,
                "state": "running",
                "row_version": expected,
                "requests": 0,
                "until": (utcnow() + timedelta(minutes=5)).isoformat(),
            }
            row.capability_cache = cache
            snapshot = model_snapshot(row)

        async def admit(_request):
            nonlocal admitted, admission_failure
            try:
                with self._transaction():
                    self._probe_identity(actor, require_session=require_session)
                    current = self.available(identifier, lock=True)
                    if not self._same_probe_model(current, snapshot):
                        raise Conflict("Model configuration changed during checking")
                    cache = deepcopy(current.capability_cache or {})
                    probe = cache.get("agent_probe") or {}
                    if (
                        probe.get("token") != token
                        or probe.get("state") != "running"
                        or probe.get("until", "") <= utcnow().isoformat()
                        or probe.get("requests", 0) >= 2
                    ):
                        raise Conflict("Capability check is no longer admitted")
                    probe["requests"] = probe.get("requests", 0) + 1
                    cache["agent_probe"] = probe
                    current.capability_cache = cache
                    next_count = probe["requests"]
                admitted = next_count
            except BusinessError as error:
                admission_failure = error.code
                raise

        key = self.settings.encryption_key
        try:
            select_protocol(snapshot)
            credential = model_credentials(snapshot, key)
            evidence = asyncio.run(
                self.gateway.validate_capability(
                    snapshot, credential, conversation_id=f"probe-{token}", on_request=admit
                )
            )
            result = asdict(evidence)
            result.pop("segments", None)
            failure = None
        except AgentGatewayError as error:
            result, failure = (
                {"requests": max(admitted, error.requests)},
                (admission_failure or error.code),
            )
        except BusinessError as error:
            result, failure = {"requests": admitted}, error.code
        except ValueError:
            result, failure = {"requests": 0}, "agent_credential_unavailable"
        with self._transaction():
            try:
                self._probe_identity(actor, require_session=require_session)
            except BusinessError as error:
                failure = failure or error.code
            row = self.session.scalar(
                select(AIModelConfig)
                .where(
                    AIModelConfig.id == int(snapshot["id"]),
                    AIModelConfig.owner_user_id == actor.user_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if row is None:
                raise NotFound("Decision model does not exist")
            changed = not self._same_probe_model(row, snapshot)
            if changed:
                failure = "agent_model_changed"
            cache = deepcopy(row.capability_cache or {})
            if (cache.get("agent_probe") or {}).get("token") != token:
                raise Conflict("A newer capability check replaced this result")
            cache["agent_probe"] = {
                "state": "failed" if failure else "complete",
                "requests": result["requests"],
                "error": failure,
                "row_version": expected,
            }
            if not failure:
                cache["agent"] = {
                    **result,
                    "row_version": expected,
                    "credential_identity": snapshot["credential_identity"],
                    "model_key": row.model_key,
                    "base_url": row.base_url,
                    "checked_at": utcnow().isoformat(),
                }
            else:
                cache.pop("agent", None)
            row.capability_cache = cache
            response = read_model(row, self.preferred_id()) if not failure else None
        if changed:
            raise Conflict("Model configuration changed during checking")
        if failure:
            raise WorkflowError(
                failure,
                "模型能力校验失败；请检查配置后手动重试",
                422 if failure == "unsupported_agent_protocol" else 502,
            )
        return response
