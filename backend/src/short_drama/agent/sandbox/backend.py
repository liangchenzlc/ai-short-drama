"""Thin SDK command streaming/cancellation around the official backend."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from contextvars import ContextVar
from datetime import timedelta
from pathlib import PurePosixPath
from threading import Event, Lock, Thread
from typing import TYPE_CHECKING, Any

from deepagents.backends.protocol import (
    EditResult,
    ExecuteResponse,
    GlobResult,
    GrepResult,
    LsResult,
    ReadResult,
    WriteResult,
)
from langchain_opensandbox import OpenSandboxBackend
from langchain_opensandbox.sandbox import DEFAULT_FILE_MODE
from opensandbox.exceptions import (
    SandboxApiException,
    SandboxConnectionException,
    SandboxException,
    SandboxTimeoutException,
    SandboxUnhealthyException,
)
from opensandbox.models import WriteEntry
from opensandbox.models.execd import RunCommandOpts
from opensandbox.models.execd_sync import ExecutionHandlersSync

if TYPE_CHECKING:
    from opensandbox import SandboxSync

    from short_drama.agent.runtime.context import RuntimeContext

from short_drama.agent.core.access import LeaseLost
from short_drama.agent.tools.runtime import execution_locked
from short_drama.core.exceptions import WorkflowError
from short_drama.schemas.assistant.operations.trace import TRACE_PREVIEW_BYTES

logger = logging.getLogger(__name__)
sandbox_call: ContextVar[tuple[RuntimeContext, str, str] | None] = ContextVar(
    "sandbox_call", default=None
)
ARCHIVE_MAX_BYTES = 4 * 1024**2
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")


def normalize_workspace_path(path: str, *, allow_root: bool = False) -> str:
    """Normalize relative or /workspace-prefixed paths safely inside /workspace."""
    cleaned = (path or "").strip()
    if "\\" in cleaned or "\x00" in cleaned or _WINDOWS_DRIVE.match(cleaned):
        raise ValueError(f"仅支持 /workspace 内的 POSIX 路径：{path}")
    raw_parts = [part for part in cleaned.split("/") if part not in {"", "."}]
    if any(part == ".." for part in raw_parts):
        raise ValueError(f"路径不允许包含上级跳转：{path}")
    if not raw_parts or raw_parts == ["workspace"]:
        if allow_root:
            return "/workspace"
        raise ValueError("文件路径不能指向工作区根目录 /workspace")
    if raw_parts[0] == "workspace":
        relative = raw_parts[1:]
    else:
        relative = raw_parts
    resolved = str(PurePosixPath("/workspace", *relative))
    if not resolved.startswith("/workspace/"):
        raise ValueError(f"路径必须位于 /workspace 内：{path}")
    return resolved


class CommandBackend(OpenSandboxBackend):
    def __init__(self, workspace: Any, scope_id: int, fence: tuple[int, str]) -> None:
        self.workspace, self.scope_id, self.fence = workspace, scope_id, fence
        self._active, self._state_lock = None, Lock()
        super().__init__(
            sandbox=workspace.ensure(scope_id, fence=fence),
            timeout=workspace.context.settings.agent_sandbox_command_timeout_seconds,
        )

    def cancel(self) -> None:
        with self._state_lock:
            execution_id = self._active
        if execution_id is not None:
            self._sandbox.commands.interrupt(execution_id)

    def execute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        effective = self._default_timeout if timeout is None else timeout
        if not 1 <= effective <= self._default_timeout:
            raise WorkflowError(
                "agent_sandbox_timeout_limit", "命令超时不能超过部署上限或关闭", 422
            )
        with self.workspace.lock(self.scope_id):
            self.workspace.admitted(self.scope_id, self.fence)
            return self._run(command, effective)

    def _run(self, command: str, timeout: int) -> ExecuteResponse:
        settings = self.workspace.context.settings
        call = sandbox_call.get()
        traced = call is not None and call[2] == "execute"
        visible, archives, stopped, finished = (
            bytearray(),
            {"stdout": bytearray(), "stderr": bytearray()},
            Event(),
            Event(),
        )
        stream_totals = {"stdout": 0, "stderr": 0}
        pending_logs = {"stdout": bytearray(), "stderr": bytearray()}
        last_flush = {"stdout": time.monotonic(), "stderr": time.monotonic()}
        total = 0

        def flush_log(stream: str, *, force: bool = False) -> None:
            if not traced or not pending_logs[stream]:
                return
            now = time.monotonic()
            if not force and len(pending_logs[stream]) < 4096 and now - last_flush[stream] < 0.2:
                return
            chunk_bytes = bytes(pending_logs[stream])
            pending_logs[stream].clear()
            last_flush[stream] = now
            try:
                self._event(
                    "sandbox.log",
                    {"stream": stream, "content": chunk_bytes.decode("utf-8", errors="ignore")},
                    call,
                )
            except LeaseLost:
                stopped.set()
                raise

        def output(message, stream):
            nonlocal total
            data = (message.text + "\n").encode("utf-8")
            total += len(data)
            stream_totals[stream] += len(data)
            remaining = settings.agent_sandbox_output_max_bytes - len(visible)
            chunk = data[: max(0, remaining)]
            visible.extend(chunk)
            if traced:
                archives[stream].extend(data[: max(0, ARCHIVE_MAX_BYTES - len(archives[stream]))])
                trace_remaining = TRACE_PREVIEW_BYTES - (stream_totals[stream] - len(data))
                trace_chunk = data[: max(0, trace_remaining)]
                if trace_chunk:
                    pending_logs[stream].extend(trace_chunk)
                    flush_log(stream)

        def init(message):
            with self._state_lock:
                self._active = message.id
            if traced:
                try:
                    self._event("sandbox.started", {"execution_id": message.id}, call)
                except LeaseLost:
                    stopped.set()
                    raise

        cancel_event = getattr(self.workspace.context, "cancel_event", None)

        def _interrupt_remote() -> None:
            stopped.set()
            try:
                self.cancel()
            except Exception:
                logger.exception(
                    "agent_sandbox_interrupt_failed", extra={"scope_id": self.scope_id}
                )
                # 删除远端容器是取消失败时的最终进程边界，不能只取消本地 await。
                self._sandbox.kill()

        def watch():
            if cancel_event is not None:
                while not finished.is_set():
                    if cancel_event.wait(0.1):
                        if not finished.is_set():
                            _interrupt_remote()
                        return
                return
            while not finished.wait(0.5):
                try:
                    self.workspace.admitted(self.scope_id, self.fence)
                except LeaseLost:
                    _interrupt_remote()
                    return

        monitor = Thread(target=watch, name="agent-sandbox-stop", daemon=True)
        monitor.start()
        try:
            execution = self._sandbox.commands.run(
                command,
                opts=RunCommandOpts(
                    timeout=timedelta(seconds=timeout), working_directory="/workspace"
                ),
                handlers=ExecutionHandlersSync(
                    on_init=init,
                    on_stdout=lambda message: output(message, "stdout"),
                    on_stderr=lambda message: output(message, "stderr"),
                    skip_accumulation=True,
                ),
            )
        except SandboxTimeoutException:
            if stopped.is_set():
                raise LeaseLost() from None
            raise WorkflowError(
                "agent_sandbox_timeout_limit", "命令执行超时，请缩小范围或分步执行", 408
            ) from None
        except (
            SandboxApiException,
            SandboxConnectionException,
            SandboxUnhealthyException,
        ):
            if stopped.is_set():
                raise LeaseLost() from None
            logger.exception("agent_sandbox_command_failed", extra={"scope_id": self.scope_id})
            raise WorkflowError(
                "agent_sandbox_error", "代码环境执行失败，请稍后重试", 503
            ) from None
        except SandboxException:
            if stopped.is_set():
                raise LeaseLost() from None
            raise
        finally:
            finished.set()
            monitor.join()
            with self._state_lock:
                self._active = None
        if stopped.is_set():
            raise LeaseLost()
        truncated = total > settings.agent_sandbox_output_max_bytes
        if traced:
            flush_log("stdout", force=True)
            flush_log("stderr", force=True)
            for stream, archived in archives.items():
                if stream_totals[stream] > TRACE_PREVIEW_BYTES:
                    self._archive(bytes(archived), call, stream_totals[stream], stream)
            self._event(
                "sandbox.finished",
                {
                    "execution_id": execution.id,
                    "exit_code": execution.exit_code,
                    "truncated": truncated,
                },
                call,
            )
        return ExecuteResponse(
            output=visible.decode("utf-8", errors="ignore"),
            exit_code=execution.exit_code if execution.exit_code is not None else -1,
            truncated=truncated,
        )

    async def aexecute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        worker = asyncio.create_task(asyncio.to_thread(self.execute, command, timeout=timeout))
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            await asyncio.to_thread(self.cancel)
            await asyncio.gather(worker, return_exceptions=True)
            raise

    def write(self, file_path: str, content: str) -> WriteResult:
        try:
            resolved = normalize_workspace_path(file_path)
        except ValueError as error:
            return WriteResult(error=str(error))
        with self.workspace.lock(self.scope_id):
            self.workspace.admitted(self.scope_id, self.fence)
            preflight_error = self._write_preflight(resolved)
            if preflight_error is not None:
                return preflight_error
            try:
                self._sandbox.files.write_files(
                    [
                        WriteEntry(
                            path=resolved,
                            data=content.encode("utf-8"),
                            mode=DEFAULT_FILE_MODE,
                        )
                    ]
                )
            except Exception as exc:
                logger.exception("agent_sandbox_write_failed", extra={"path": resolved})
                return WriteResult(error=f"写入文件 '{resolved}' 失败：{exc}")
            return WriteResult(path=resolved)

    async def awrite(self, file_path: str, content: str) -> WriteResult:
        return await asyncio.to_thread(self.write, file_path, content)

    def _event(self, kind: str, payload: dict, call: tuple[RuntimeContext, str, str]) -> None:
        from short_drama.agent.core.events import append_event

        context, call_id, _name = call
        session_ctx = (
            context.locked_session()
            if hasattr(context, "locked_session")
            else context.factory.begin()
        )
        with session_ctx as session:
            conversation, _task, run, operation = execution_locked(session, context, call_id)
            if context.events is not None:
                context.events.sandbox_locked(session, conversation, run, operation, kind, payload)
            append_event(
                session,
                conversation,
                kind,
                {
                    "scope_id": str(self.scope_id),
                    "operation_id": str(operation.id),
                    "tool_call_id": str(operation.tool_call_id),
                    **payload,
                },
                run_id=run.id,
            )

    def _archive(
        self,
        data: bytes,
        call: tuple[RuntimeContext, str, str],
        total: int,
        stream: str = "combined",
    ) -> None:
        from short_drama.agent.runtime.trace_content import display_safe
        from short_drama.agent.sandbox.resources import publish_file

        context, call_id, _ = call
        reference = publish_file(
            context,
            call_id,
            f"command-{stream}.log",
            display_safe(data.decode("utf-8", errors="ignore")).encode("utf-8"),
            "text/plain",
            source="sandbox_log",
        )
        self._event(
            "sandbox.log.archived",
            {
                "resource_ref": reference,
                "total_bytes": total,
                "archive_truncated": total > len(data),
                "stream": stream,
            },
            call,
        )


class ScopedBackend(OpenSandboxBackend):
    """An initialized backend facade resolves the real scope only inside a tool call."""

    def __init__(self) -> None:
        pass

    def _bound(self) -> CommandBackend:
        call = sandbox_call.get()
        if call is None:
            raise WorkflowError("agent_sandbox_scope", "代码工具缺少可信执行范围", 403)
        context = call[0]
        return context.sandbox.backend(context.scope_id, fence=context.fence)

    @property
    def _sandbox(self) -> SandboxSync:
        return self._bound()._sandbox

    def execute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        return self._bound().execute(command, timeout=timeout)

    async def aexecute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        # ContextVar 随 to_thread 传播；创建与重连同样不能阻塞图线程。
        binding = asyncio.create_task(asyncio.to_thread(self._bound))
        try:
            backend = await asyncio.shield(binding)
        except asyncio.CancelledError:
            await asyncio.gather(binding, return_exceptions=True)
            raise
        return await backend.aexecute(command, timeout=timeout)

    def ls(self, path: str) -> LsResult:
        try:
            resolved = normalize_workspace_path(path, allow_root=True)
        except ValueError as error:
            return LsResult(error=str(error))
        return super().ls(resolved)

    async def als(self, path: str) -> LsResult:
        return await asyncio.to_thread(self.ls, path)

    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        try:
            resolved = normalize_workspace_path(file_path)
        except ValueError as error:
            return ReadResult(error=str(error))
        result = super().read(resolved, offset, limit)
        if result.file_data and result.file_data["encoding"] != "utf-8":
            return ReadResult(error="二进制文件请显式导出为 ResourceRef，不能直接送入模型")
        return result

    async def aread(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        return await asyncio.to_thread(self.read, file_path, offset, limit)

    def write(self, file_path: str, content: str) -> WriteResult:
        return self._bound().write(file_path, content)

    async def awrite(self, file_path: str, content: str) -> WriteResult:
        return await asyncio.to_thread(self.write, file_path, content)

    def edit(
        self,
        file_path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> EditResult:
        try:
            resolved = normalize_workspace_path(file_path)
        except ValueError as error:
            return EditResult(error=str(error))
        return super().edit(resolved, old_string, new_string, replace_all=replace_all)

    async def aedit(
        self,
        file_path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> EditResult:
        return await asyncio.to_thread(
            self.edit, file_path, old_string, new_string, replace_all=replace_all
        )

    def glob(self, pattern: str, path: str | None = None) -> GlobResult:
        try:
            resolved = normalize_workspace_path(path or "/workspace", allow_root=True)
        except ValueError as error:
            return GlobResult(error=str(error))
        return super().glob(pattern, resolved)

    async def aglob(self, pattern: str, path: str | None = None) -> GlobResult:
        return await asyncio.to_thread(self.glob, pattern, path)

    def grep(
        self,
        pattern: str,
        path: str | None = None,
        glob: str | None = None,
        *,
        max_count: int | None = None,
    ) -> GrepResult:
        try:
            resolved = normalize_workspace_path(path or "/workspace", allow_root=True)
        except ValueError as error:
            return GrepResult(error=str(error))
        return super().grep(pattern, resolved, glob, max_count=max_count)

    async def agrep(
        self,
        pattern: str,
        path: str | None = None,
        glob: str | None = None,
        *,
        max_count: int | None = None,
    ) -> GrepResult:
        return await asyncio.to_thread(self.grep, pattern, path, glob, max_count=max_count)
