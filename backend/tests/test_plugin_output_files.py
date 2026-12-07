"""Only a live, host-bound model-tool capability may publish new output files."""

import asyncio
from types import SimpleNamespace

import pytest

from deerflow.config.paths import Paths
from deerflow.extensions.output_files import OutputFilesAccess, publish_host_files


def test_host_publication_is_create_only_and_confined(tmp_path):
    paths = Paths(tmp_path)
    files = {"source.json": b'{"amount":"9007199254740993.01"}'}
    first = publish_host_files(paths, "owner", "thread", files)
    second = publish_host_files(paths, "owner", "thread", files)
    assert first != second
    path = paths.resolve_virtual_path("thread", first["source.json"], user_id="owner")
    assert path.read_bytes() == files["source.json"]
    with pytest.raises(ValueError):
        publish_host_files(paths, "owner", "thread", {"../escape": b"x"})
    assert not (tmp_path / "escape").exists()


def test_host_publication_does_not_follow_owner_symlinks(tmp_path):
    paths = Paths(tmp_path)
    (tmp_path / "users").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "users" / "owner").symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        publish_host_files(paths, "owner", "thread", {"source.json": b"x"})
    assert list(outside.iterdir()) == []


@pytest.mark.asyncio
async def test_capability_rejects_expired_missing_identity_and_revoked_policy(monkeypatch):
    runtime = SimpleNamespace(context={"user_id": "owner", "thread_id": "thread", "run_id": "run"}, state={})
    access = OutputFilesAccess(runtime)
    with pytest.raises(Exception, match="expired"):
        await access.publish({"source.json": b"x"})
    checks = []

    async def denied(*args):
        checks.append(True)
        raise PermissionError("denied")

    monkeypatch.setattr(access, "_authorize", denied)
    async with access:
        with pytest.raises(PermissionError):
            await access.publish({"source.json": b"x"})
    assert checks == [True]
    async with OutputFilesAccess(SimpleNamespace(context={}, state={})) as missing:
        with pytest.raises(ValueError):
            await missing.publish({"source.json": b"x"})


@pytest.mark.asyncio
async def test_publication_syncs_exact_bytes_and_rechecks_grants(monkeypatch, tmp_path):
    import deerflow.extensions.output_files as module
    import deerflow.sandbox.artifact_snapshot as snapshots
    import deerflow.sandbox.sandbox_provider as providers
    import deerflow.sandbox.tools as tools

    runtime = SimpleNamespace(context={"user_id": "owner", "thread_id": "thread", "run_id": "run"}, config={}, state={})
    sandbox = SimpleNamespace()

    async def initialize(runtime):
        return sandbox

    monkeypatch.setattr(tools, "ensure_sandbox_initialized_async", initialize)
    monkeypatch.setattr(providers, "get_sandbox_provider", lambda: SimpleNamespace(uses_thread_data_mounts=False))
    paths = Paths(tmp_path)
    monkeypatch.setattr(module, "get_paths", lambda: paths)
    synced = []
    monkeypatch.setattr(snapshots, "publish_snapshot", lambda *args, **kwargs: synced.append((args, kwargs)))
    access = OutputFilesAccess(runtime)
    grants = []

    async def authorize(path):
        grants.append(path)

    monkeypatch.setattr(access, "_authorize", authorize)
    async with access:
        result = await access.publish({"data.json": b'{"money":"0.0001"}'})
    assert len(grants) == 3 and len(set(grants)) == 1
    assert paths.resolve_virtual_path("thread", result["data.json"], user_id="owner").read_bytes() == b'{"money":"0.0001"}'
    assert synced[0][0][0] is sandbox and synced[0][0][2] == b'{"money":"0.0001"}'
    assert synced[0][1]["area"] == "outputs"
    with pytest.raises(PermissionError, match="expired"):
        await access.publish({"data.json": b"x"})


@pytest.mark.asyncio
async def test_native_output_policy_denies_before_publication(monkeypatch):
    import deerflow.extensions.output_files as module
    from deerflow.authz.rbac import RbacAuthorizationProvider

    provider = RbacAuthorizationProvider(roles={"finance": {"tools": {"allow": ["write_file"]}}, "aftersales": {"tools": {"allow": []}}})
    monkeypatch.setattr(module, "get_app_config", lambda: SimpleNamespace(authorization=SimpleNamespace(enabled=True, default_role="aftersales")))
    monkeypatch.setattr(module, "resolve_authorization_provider", lambda _: provider)
    for role in ("finance", "aftersales"):
        runtime = SimpleNamespace(context={"user_id": "owner", "thread_id": "thread", "run_id": "run", "user_role": role}, state={})
        access = OutputFilesAccess(runtime)
        if role == "finance":
            await access._authorize("/mnt/user-data/outputs/new/data.json")
        else:
            with pytest.raises(PermissionError):
                await access._authorize("/mnt/user-data/outputs/new/data.json")


def test_fixed_destination_never_overwrites_existing_bytes(tmp_path):
    paths = Paths(tmp_path)
    folder = "plugin-" + "a" * 32
    result = publish_host_files(paths, "owner", "thread", {"data.json": b"original"}, folder=folder)
    with pytest.raises(FileExistsError):
        publish_host_files(paths, "owner", "thread", {"data.json": b"changed"}, folder=folder)
    assert paths.resolve_virtual_path("thread", result["data.json"], user_id="owner").read_bytes() == b"original"


@pytest.mark.asyncio
async def test_cancellation_drains_file_io_before_revocation(monkeypatch):
    import deerflow.extensions.output_files as module
    import deerflow.sandbox.sandbox_provider as providers
    import deerflow.sandbox.tools as tools

    runtime = SimpleNamespace(context={"user_id": "owner", "thread_id": "thread", "run_id": "run"}, config={}, state={})
    entered, release = asyncio.Event(), asyncio.Event()
    completed = []

    async def initialize(runtime):
        return SimpleNamespace()

    async def file_io(*args, **kwargs):
        entered.set()
        await release.wait()
        completed.append(True)
        return {"data.json": "/mnt/user-data/outputs/new/data.json"}

    monkeypatch.setattr(tools, "ensure_sandbox_initialized_async", initialize)
    monkeypatch.setattr(providers, "get_sandbox_provider", lambda: SimpleNamespace(uses_thread_data_mounts=True))
    monkeypatch.setattr(module, "run_file_io", file_io)
    access = OutputFilesAccess(runtime)

    async def authorize(path):
        pass

    monkeypatch.setattr(access, "_authorize", authorize)

    async def run():
        async with access:
            await access.publish({"data.json": b"x"})

    task = asyncio.create_task(run())
    await entered.wait()
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done() and access.active
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert completed == [True] and not access.active


@pytest.mark.asyncio
async def test_remote_cancel_owns_only_its_publication_command(monkeypatch, tmp_path):
    import threading

    import deerflow.extensions.output_files as module
    import deerflow.sandbox.artifact_snapshot as snapshots
    import deerflow.sandbox.sandbox_provider as providers
    import deerflow.sandbox.tools as tools
    from deerflow.sandbox.command_scope import CommandScopes, current_command_scope

    entered = threading.Event()
    scopes = CommandScopes()
    other = scopes.get("other-command")
    cancelled = []
    sandbox = SimpleNamespace(supports_command_cancellation=True, _command_scopes=scopes)

    def cancel(owner):
        cancelled.append(owner)
        scopes.request_cancel(owner)

    sandbox.request_command_cancel = cancel
    sandbox.release_command_scope = scopes.release

    async def initialize(runtime):
        return sandbox

    def synchronize(*args, **kwargs):
        scope = current_command_scope(sandbox)
        assert scope is not None
        entered.set()
        assert scope.cancelled.wait(3), "cancellation must signal this publication"
        scope.check()

    monkeypatch.setattr(tools, "ensure_sandbox_initialized_async", initialize)
    monkeypatch.setattr(providers, "get_sandbox_provider", lambda: SimpleNamespace(uses_thread_data_mounts=False))
    monkeypatch.setattr(snapshots, "publish_snapshot", synchronize)
    monkeypatch.setattr(module, "get_paths", lambda: Paths(tmp_path))
    runtime = SimpleNamespace(context={"user_id": "owner", "thread_id": "thread", "run_id": "run"}, config={}, state={})
    access = OutputFilesAccess(runtime)

    async def authorize(path):
        pass

    monkeypatch.setattr(access, "_authorize", authorize)

    async def run():
        async with access:
            await access.publish({"source.json": b"{}"})

    task = asyncio.create_task(run())
    assert await asyncio.to_thread(entered.wait, 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(cancelled) == 1 and cancelled[0].startswith("output-")
    assert scopes.find(cancelled[0]) is None
    assert not other.cancelled.is_set() and not access.active
