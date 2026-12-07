"""Host-bound output publication for trusted plugin model tools."""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from collections.abc import Mapping
from functools import partial

from deerflow.authz.principal import build_principal_from_context
from deerflow.authz.provider import AuthzDecision, AuthzRequest
from deerflow.authz.runtime import resolve_authorization_provider
from deerflow.config.app_config import get_app_config
from deerflow.config.paths import Paths, get_paths
from deerflow.runtime.user_context import resolve_runtime_user_id
from deerflow.utils.file_io import await_drained, run_file_io

MAX_BYTES = 8 * 1024 * 1024


def validate_files(files: Mapping[str, bytes]) -> None:
    if not isinstance(files, Mapping) or not 1 <= len(files) <= 8:
        raise ValueError("Expected one to eight output files")
    if any(not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", name) or not isinstance(body, bytes) for name, body in files.items()):
        raise ValueError("Expected plain filenames and exact bytes")
    if sum(len(body) for body in files.values()) > MAX_BYTES:
        raise ValueError("Output files exceed 8 MiB")


def publish_host_files(paths: Paths, owner: str, thread: str, files: Mapping[str, bytes], *, folder: str | None = None) -> dict[str, str]:
    """Descriptor-confined creation; never follow a user-tree symlink."""
    validate_files(files)
    if os.name != "posix":
        raise ValueError("Safe output publication requires POSIX")
    relative = paths.sandbox_outputs_dir(thread, user_id=owner).relative_to(paths.base_dir)
    base = paths.base_dir.resolve()
    base.mkdir(parents=True, exist_ok=True)
    folder = folder or "plugin-" + uuid.uuid4().hex
    if not re.fullmatch(r"plugin-[0-9a-f]{32}", folder):
        raise ValueError("Invalid output directory")
    directory = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in (*relative.parts, folder):
            try:
                os.mkdir(part, 0o755, dir_fd=directory)
            except FileExistsError:
                if part == folder:
                    raise
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        for name, content in files.items():
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=directory)
            with os.fdopen(fd, "wb") as target:
                target.write(content)
                target.flush()
                os.fsync(target.fileno())
        return {name: "/mnt/user-data/outputs/" + folder + "/" + name for name in files}
    finally:
        os.close(directory)


class OutputFilesAccess:
    def __init__(self, runtime):
        self.runtime = runtime
        self.active = False
        self.lock = asyncio.Lock()

    async def __aenter__(self):
        self.active = True
        return self

    async def __aexit__(self, *_):
        self.active = False

        # A retained handle cannot keep publishing after its handler returns.
        async def drain():
            async with self.lock:
                pass

        await await_drained(drain())

    async def _authorize(self, path: str) -> None:
        config = await asyncio.to_thread(get_app_config)
        authz = config.authorization
        if authz.enabled is not True:
            return
        provider = await asyncio.to_thread(resolve_authorization_provider, authz)
        if provider is None:
            raise PermissionError("Output publication denied")
        principal = build_principal_from_context(self.runtime.context, default_role=authz.default_role)
        names = await asyncio.to_thread(provider.filter_resources, principal, "tool", ["write_file"])
        if not isinstance(names, list) or "write_file" not in names:
            raise PermissionError("Output publication denied")
        decision = await provider.aauthorize(AuthzRequest(principal=principal, resource="tool", action="call", target="write_file", context={"tool_input": {"path": path, "append": False}}))
        if not isinstance(decision, AuthzDecision) or decision.allow is not True:
            raise PermissionError("Output publication denied")

    async def publish(self, files: Mapping[str, bytes]) -> dict[str, str]:
        async with self.lock:
            if not self.active:
                raise PermissionError("Output handle expired")
            context = self.runtime.context
            if not isinstance(context, Mapping) or any(not isinstance(context.get(key), str) or not context[key] for key in ("user_id", "thread_id", "run_id")):
                raise ValueError("Output publication needs host-bound owner/thread/run")
            validate_files(files)
            files = dict(files)
            folder = "plugin-" + uuid.uuid4().hex
            virtual_paths = {name: "/mnt/user-data/outputs/" + folder + "/" + name for name in files}
            # Authorize every actual destination before acquiring a sandbox or writing.
            for path in virtual_paths.values():
                await self._authorize(path)
            from deerflow.sandbox.overwrite import unwrap_sandbox
            from deerflow.sandbox.sandbox_provider import get_sandbox_provider
            from deerflow.sandbox.tools import ensure_sandbox_initialized_async

            _, fork_restored = unwrap_sandbox(self.runtime.state.get("sandbox"))
            if fork_restored:
                raise ValueError("Output publication is unavailable in a borrowed sandbox")
            sandbox = await ensure_sandbox_initialized_async(self.runtime)
            owner = resolve_runtime_user_id(self.runtime)
            paths = await asyncio.to_thread(get_paths)
            provider = get_sandbox_provider()
            # Drain publication before releasing this request or its runtime lease.
            if not self.active:
                raise PermissionError("Output handle expired")
            for path in virtual_paths.values():
                await self._authorize(path)
            if not self.active:
                raise PermissionError("Output handle expired")
            result = await await_drained(run_file_io(publish_host_files, paths, owner, context["thread_id"], files, folder=folder))
            for name, path in result.items():
                await self._authorize(path)
                if not self.active:
                    raise PermissionError("Output handle expired")
                if not provider.uses_thread_data_mounts:
                    from deerflow.sandbox.artifact_snapshot import publish_snapshot
                    from deerflow.sandbox.command_scope import command_owner
                    from deerflow.sandbox.lease import run_sync_lifecycle_operation

                    scope = "output-" + uuid.uuid4().hex

                    def synchronize():
                        try:
                            with command_owner(sandbox, scope):
                                publish_snapshot(sandbox, path.removeprefix("/mnt/user-data/outputs/"), files[name], area="outputs", max_bytes=MAX_BYTES)
                        finally:
                            if getattr(sandbox, "supports_command_cancellation", False):
                                sandbox.release_command_scope(scope)

                    cancel = partial(sandbox.request_command_cancel, scope) if getattr(sandbox, "supports_command_cancellation", False) else None
                    await run_sync_lifecycle_operation(synchronize, _on_cancel=cancel)
            return result
