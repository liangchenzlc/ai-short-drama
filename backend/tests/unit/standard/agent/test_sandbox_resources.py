"""Resource paths and general files cannot escape the authorized workspace."""

import hashlib
import importlib
import io
from contextlib import contextmanager

import pytest

from short_drama.agent.resources.contracts import ResourceRef
from short_drama.core.exceptions import BusinessError
from short_drama.service.media.files.storage import StorageService


def resources():
    try:
        return importlib.import_module("short_drama.agent.sandbox.resources")
    except ModuleNotFoundError:
        pytest.fail("缺少 scope 沙箱资源交接实现")


@pytest.mark.parametrize("path", ["../secret", "/etc/passwd", "C:/secret", "a\\b", "a/../b", ""])
def test_import_export_reject_nonrelative_paths_before_io(path):
    with pytest.raises(BusinessError):
        resources().workspace_path(path)


def test_workspace_path_accepts_relative_and_workspace_prefixed_paths():
    assert resources().workspace_path("ep1_script.md") == "/workspace/ep1_script.md"
    assert resources().workspace_path("/workspace/ep1_script.md") == "/workspace/ep1_script.md"


def test_command_backend_write_overwrites_existing_file_and_normalizes_path():
    from contextlib import nullcontext
    from types import SimpleNamespace

    from short_drama.agent.sandbox.backend import CommandBackend, normalize_workspace_path

    assert normalize_workspace_path("ep1_script.md") == "/workspace/ep1_script.md"
    assert normalize_workspace_path("/ep1_script.md") == "/workspace/ep1_script.md"
    assert normalize_workspace_path("/workspace/ep1_script.md") == "/workspace/ep1_script.md"
    assert normalize_workspace_path("/", allow_root=True) == "/workspace"
    with pytest.raises(ValueError):
        normalize_workspace_path("../escape.md")

    written = []
    backend = CommandBackend.__new__(CommandBackend)
    backend.scope_id, backend.fence = 1, (1, "lease")
    backend.workspace = SimpleNamespace(
        lock=lambda _scope: nullcontext(),
        admitted=lambda *_a: None,
    )
    backend._write_preflight = lambda _path: None
    backend._sandbox = SimpleNamespace(
        files=SimpleNamespace(write_files=lambda entries: written.extend(entries))
    )
    first = backend.write("ep1_script.md", "第一稿")
    second = backend.write("/workspace/ep1_script.md", "第二稿覆写")
    assert first.error is None and first.path == "/workspace/ep1_script.md"
    assert second.error is None and second.path == "/workspace/ep1_script.md"
    assert [entry.data for entry in written] == ["第一稿".encode(), "第二稿覆写".encode()]


def test_skill_materialization_paths_separate_scope_activation_and_frozen_version():
    module = resources()
    first = module.skill_path("71", "abc", "scripts/run.py", "a" * 64)
    other = module.skill_path("72", "abc", "scripts/run.py", "a" * 64)
    version = module.skill_path("71", "abc", "scripts/run.py", "b" * 64)
    assert first.startswith(".skills/71/abc/") and first.endswith("/scripts/run.py")
    assert len({first, other, version}) == 3


def test_materialized_siblings_share_verified_package_root_but_keep_individual_checksums(
    monkeypatch,
):
    from types import SimpleNamespace

    module = resources()
    files = {
        "scripts/run.py": b"from helper import value\nprint(value)\n",
        "scripts/helper.py": b"value = 'frozen'\n",
        "assets/template.json": b'{"version":1}',
    }
    manifest = [
        {
            "path": path,
            "kind": "script" if path.endswith(".py") else "template",
            "byte_size": len(data),
            "checksum_sha256": hashlib.sha256(data).hexdigest(),
            "bucket": "skills",
            "object_name": path,
        }
        for path, data in files.items()
    ]
    version = SimpleNamespace(
        owner_user_id=1,
        skill_key="method",
        content_version=1,
        checksum_sha256="a" * 64,
        resources=manifest,
    )
    state = {
        "skill_activations": [
            {
                "id": "active",
                "active": True,
                "task_id": "3",
                "scope_id": "71",
                "skill": {
                    "id": "method",
                    "version_id": "9",
                    "content_version": "1",
                    "package_checksum": "a" * 64,
                },
            }
        ]
    }

    @contextmanager
    def transaction():
        yield SimpleNamespace(get=lambda *_: version)

    class Storage:
        def __init__(self, *_):
            pass

        @contextmanager
        def open(self, locator):
            yield io.BytesIO(files[locator.removeprefix("minio://skills/")])

        def close(self):
            pass

    @contextmanager
    def lock(_scope):
        yield

    context = SimpleNamespace(
        scope_id=71,
        settings=None,
        fence=(1, "lease"),
        factory=SimpleNamespace(begin=transaction),
        sandbox=SimpleNamespace(backend=lambda *_a, **_kw: object(), lock=lock),
    )
    monkeypatch.setattr(
        module,
        "execution_locked",
        lambda *_: (
            SimpleNamespace(scope_version=3, id=2, owner_user_id=1),
            SimpleNamespace(id=3, conversation_id=2, execution_target=None),
            None,
            SimpleNamespace(task_id=3, scope_id=71),
        ),
    )
    monkeypatch.setattr(module, "MinioStorage", Storage)
    monkeypatch.setattr(module, "StorageService", lambda storage, _settings: storage)
    uploaded = {}

    def upload(_backend, relative, data, checksum):
        assert hashlib.sha256(data).hexdigest() == checksum
        uploaded[relative] = data
        return "/workspace/" + relative

    monkeypatch.setattr(module, "_upload", upload)
    service = module.SandboxResourceService(context, "call", state=state)
    for path in files:
        result = service.materialize_skill_resource(
            module.MaterializeSkillResource(activation_id="active", path=path)
        )
        assert result["path"] == f"/workspace/.skills/71/active/{'a' * 64}/{path}"
        assert result["resource_ref"]["checksum"] == hashlib.sha256(files[path]).hexdigest()
    assert list(uploaded.values()) == list(files.values())


class Objects:
    def __init__(self):
        self.objects = {}

    def stat(self, bucket, key):
        from short_drama.core.exceptions import NotFound

        if (bucket, key) not in self.objects:
            raise NotFound("missing")
        return self.objects[bucket, key]

    def put(self, bucket, key, data, length, content_type):
        from short_drama.storage.models import StoredObject

        self.data = data.read()
        stored = StoredObject(
            bucket=bucket,
            object_name=key,
            storage_locator=f"minio://{bucket}/{key}",
            size=length,
            content_type=content_type,
        )
        self.objects[bucket, key] = stored
        return stored


def test_freeze_general_file_is_immutable_without_mediafile():
    from types import SimpleNamespace

    objects = Objects()
    storage = StorageService(
        objects,
        SimpleNamespace(
            minio_image_bucket="image", minio_audio_bucket="audio", minio_video_bucket="video"
        ),
    )
    stored = storage.freeze_agent_resource(
        b"a,b\n1,2\n", invocation_id="operation:19", content_type="text/csv"
    )
    again = storage.freeze_agent_resource(
        b"a,b\n1,2\n", invocation_id="operation:19", content_type="text/csv"
    )
    assert stored == again and objects.data == b"a,b\n1,2\n"
    assert "/agent-harness/operation/19/" in stored.storage_locator
    reference = ResourceRef(
        kind="file",
        ref_id="sandbox:19:result.csv",
        uri=stored.storage_locator,
        source="sandbox_artifact",
        checksum=hashlib.sha256(objects.data).hexdigest(),
    )
    assert reference.kind == "file"


def test_unknown_file_is_never_model_hydrated():
    from short_drama.agent.resources.contracts import HydrationIntent
    from short_drama.agent.resources.resolver import ResourceResolver

    class Storage:
        @contextmanager
        def open(self, _locator):
            pytest.fail("未知二进制不能被模型水合")
            yield io.BytesIO(b"binary")

    reference = ResourceRef(
        kind="file", ref_id="f", uri="minio://image/f", source="sandbox_artifact"
    )
    with pytest.raises(BusinessError):
        ResourceResolver(Storage()).freeze(
            HydrationIntent(
                resource=reference, purpose="inspect", tool_call_id="c", invocation_id="turn:1"
            )
        )


def test_export_text_mime_does_not_inherit_windows_registry_file_associations():
    module = resources()
    assert getattr(module, "artifact_mime", lambda _: None)("result.csv") == "text/csv"


def test_streamed_unicode_truncation_keeps_model_and_event_output_within_byte_limit():
    from threading import Lock
    from types import SimpleNamespace

    from short_drama.agent.sandbox.backend import CommandBackend, sandbox_call

    events = []

    def run(_command, *, opts, handlers):
        handlers.on_stdout(SimpleNamespace(text="汉" * 21846))
        return SimpleNamespace(id="execution", exit_code=0)

    backend = CommandBackend.__new__(CommandBackend)
    backend.workspace = SimpleNamespace(
        context=SimpleNamespace(settings=SimpleNamespace(agent_sandbox_output_max_bytes=65536)),
        admitted=lambda *_: None,
    )
    backend.scope_id, backend.fence = 1, (1, "lease")
    backend._sandbox = SimpleNamespace(commands=SimpleNamespace(run=run))
    backend._state_lock = Lock()
    backend._event = lambda name, payload, call: events.append((name, payload))
    backend._archive = lambda *_: None
    token = sandbox_call.set((None, "call", "execute"))
    try:
        result = backend._run("unicode-output", 120)
    finally:
        sandbox_call.reset(token)
    assert result.truncated and len(result.output.encode("utf-8")) <= 65536
    assert (
        sum(
            len(payload["content"].encode("utf-8"))
            for name, payload in events
            if name == "sandbox.log"
        )
        <= 65536
    )


def test_workspace_scope_rejects_missing_execution_fence(monkeypatch):
    from types import SimpleNamespace

    from short_drama.agent.core.access import LeaseLost
    from short_drama.agent.sandbox import workspace

    run = SimpleNamespace(initiated_by=1, lease_token="live", cancel_requested=False, id=1)
    monkeypatch.setattr(workspace, "lock_run", lambda *_: (None, None, run))
    monkeypatch.setattr(workspace, "may_decide", lambda *_: True)
    service = workspace.SandboxWorkspaceService(SimpleNamespace(run_id=1, owner_id=1))
    with pytest.raises(LeaseLost):
        service._scope(SimpleNamespace(scalar=lambda _: object()), 1, None)


def test_upload_and_checked_path_scripts_execute_ready_same_and_conflict(tmp_path):
    import pathlib
    import shlex
    import subprocess
    import sys
    from types import SimpleNamespace

    from short_drama.core.exceptions import Conflict

    module = resources()
    workspace_dir = tmp_path / "workspace"
    workspace_dir.mkdir()
    uploads = []

    class LocalPythonBackend:
        def execute(self, command: str):
            parts = shlex.split(command)
            assert parts[:2] == ["python3", "-c"]
            script = parts[2]
            compile(script, "<sandbox-script>", "exec")
            rewritten = script.replace("/workspace", workspace_dir.as_posix())
            proc = subprocess.run(
                [sys.executable, "-c", rewritten],
                capture_output=True,
                text=True,
                check=False,
            )
            return SimpleNamespace(
                exit_code=proc.returncode,
                output=(proc.stdout + proc.stderr),
            )

        def upload_files(self, files):
            responses = []
            for path, data in files:
                uploads.append((path, data))
                pathlib.Path(path).write_bytes(data)
                responses.append(SimpleNamespace(path=path, error=None))
            return responses

    backend = LocalPythonBackend()
    content = b"print('ok')\n"
    checksum = hashlib.sha256(content).hexdigest()
    relative = ".skills/1/act/chk/scripts/check.py"

    # 1. READY -> creates parent directories and uploads
    first = module._upload(backend, relative, content, checksum)
    assert pathlib.Path(first).as_posix().endswith("/.skills/1/act/chk/scripts/check.py")
    assert len(uploads) == 1

    # 2. SAME -> idempotent without re-uploading
    second = module._upload(backend, relative, content, checksum)
    assert second == first and len(uploads) == 1

    # 3. CONFLICT -> raises Conflict when file was modified
    pathlib.Path(first).write_bytes(b"modified")
    with pytest.raises(Conflict):
        module._upload(backend, relative, content, checksum)

    # 4. _checked_path compiles & verifies existing file
    verified = module._checked_path(backend, relative, existing=True)
    assert verified == first


def test_remove_workspace_script_compiles_cleanly(monkeypatch):
    import shlex
    from types import SimpleNamespace

    from short_drama.agent.sandbox import workspace

    captured = []

    class FakeMaintenance:
        def __init__(self):
            self.commands = SimpleNamespace(run=self._run)

        def _run(self, command: str):
            captured.append(command)
            return SimpleNamespace(exit_code=0)

        def destroy(self):
            pass

    monkeypatch.setattr(workspace.SandboxSync, "create", lambda *a, **kw: FakeMaintenance())
    service = SimpleNamespace(
        context=SimpleNamespace(settings=SimpleNamespace(agent_sandbox_workspace_root="/srv/ws")),
        connection=lambda: None,
    )
    workspace._remove_workspace(service, "/srv/ws/run-7/scope-9", "img:v1", 7, 9)
    assert len(captured) == 1
    parts = shlex.split(captured[0])
    assert parts[:2] == ["python3", "-c"]
    compile(parts[2], "<cleanup-script>", "exec")


def test_command_backend_translates_timeout_and_preserves_lease_cancellation():
    from threading import Lock
    from types import SimpleNamespace

    from opensandbox.exceptions import (
        SandboxConnectionException,
        SandboxInternalException,
        SandboxTimeoutException,
    )

    from short_drama.agent.core.access import LeaseLost
    from short_drama.agent.sandbox.backend import CommandBackend, sandbox_call
    from short_drama.core.exceptions import WorkflowError

    def make_backend(run_fn, event_fn=None):
        backend = CommandBackend.__new__(CommandBackend)
        backend.workspace = SimpleNamespace(
            context=SimpleNamespace(settings=SimpleNamespace(agent_sandbox_output_max_bytes=65536)),
            admitted=lambda *_: None,
        )
        backend.scope_id, backend.fence, backend._state_lock = 1, (1, "lease"), Lock()
        backend._sandbox = SimpleNamespace(commands=SimpleNamespace(run=run_fn))
        backend._event = event_fn or (lambda *_a: None)
        backend._archive = lambda *_a: None
        return backend

    token = sandbox_call.set((None, "call", "execute"))
    try:
        timeout_backend = make_backend(
            lambda *_a, **_kw: (_ for _ in ()).throw(SandboxTimeoutException("timed out"))
        )
        with pytest.raises(WorkflowError) as exc_timeout:
            timeout_backend._run("sleep 999", 5)
        assert exc_timeout.value.code == "agent_sandbox_timeout_limit"

        conn_backend = make_backend(
            lambda *_a, **_kw: (_ for _ in ()).throw(SandboxConnectionException("down"))
        )
        with pytest.raises(WorkflowError) as exc_conn:
            conn_backend._run("echo hi", 5)
        assert exc_conn.value.code == "agent_sandbox_error"

        def run_with_init_lease_loss(_cmd, *, opts, handlers):
            try:
                handlers.on_init(SimpleNamespace(id="exec-1"))
            except Exception as err:
                raise SandboxInternalException(f"wrapped: {err}") from err

        lease_backend = make_backend(
            run_with_init_lease_loss,
            event_fn=lambda *_a: (_ for _ in ()).throw(LeaseLost()),
        )
        with pytest.raises(LeaseLost):
            lease_backend._run("echo hi", 5)

        internal_backend = make_backend(
            lambda *_a, **_kw: (_ for _ in ()).throw(SandboxInternalException("real bug"))
        )
        with pytest.raises(SandboxInternalException):
            internal_backend._run("echo hi", 5)
    finally:
        sandbox_call.reset(token)
