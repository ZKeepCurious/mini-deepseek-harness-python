from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

from ..seams.sandbox_local import SandboxUnavailableError
from .runtime import (
    DEFAULT_MAX_LOG_BYTES,
    DEFAULT_MAX_TIMEOUT_MS,
    DEFAULT_TIMEOUT_MS,
    MIN_LOG_MARKER_BYTES,
    _BindingHost,
    _collect,
    _coerce_sandbox_policy,
    _subprocess_flags,
    _terminate,
)
from .service import PtcRuntime, validate_binding_namespaces
from .types import PtcRunFailure, PtcRunRequest, PtcRunResult, PtcRunSandbox, PtcRunSpec

__all__ = [
    "NODE_WORKER",
    "NodeTypeScriptPtcRuntime",
    "PtcNodeUnavailable",
    "PtcRuntimeConflict",
    "install_ptc_runtime_node",
    "resolve_node_bin",
]

NODE_WORKER = Path(__file__).with_name("node_worker.js")


class PtcNodeUnavailable(RuntimeError):
    """TypeScript PTC 轨要求 Node，缺失时 fail-closed（不降级 Python）。"""

    code = "PTC_NODE_UNAVAILABLE"


class PtcRuntimeConflict(RuntimeError):
    """同一 stateOwner 并发 run（上游 PTC_RUNTIME_CONFLICT）。"""

    code = "PTC_RUNTIME_CONFLICT"


def resolve_node_bin(explicit: str | None = None) -> str:
    if explicit:
        if os.path.isfile(explicit):
            return explicit
        raise PtcNodeUnavailable(
            f"ptc-runtime-node: nodeBin {explicit!r} is not an executable regular file")
    found = shutil.which("node")
    if found is None or not os.path.isfile(found):
        raise PtcNodeUnavailable(
            "ptc-runtime-node: Node executable not found; TypeScript PTC refuses to start")
    return found


class NodeTypeScriptPtcRuntime(PtcRuntime):
    """Node worker + scoped-repl TypeScript PTC（上游 ptc-runtime-node）。"""

    language = "typescript"
    isolation = "process"
    program_format = "scoped-repl"
    retains_state = True

    def __init__(self, *, node_bin: str | None = None,
                 timeout_ms: int = DEFAULT_TIMEOUT_MS,
                 max_timeout_ms: int = DEFAULT_MAX_TIMEOUT_MS,
                 max_log_bytes: int = DEFAULT_MAX_LOG_BYTES,
                 cwd: str | None = None,
                 ctx=None) -> None:
        super().__init__()
        self._ctx = ctx
        self._node = resolve_node_bin(node_bin)
        if not isinstance(max_log_bytes, int) or isinstance(max_log_bytes, bool) \
                or max_log_bytes < MIN_LOG_MARKER_BYTES:
            raise ValueError(
                f"ptc-runtime-node: maxLogBytes must be an integer no smaller than "
                f"{MIN_LOG_MARKER_BYTES}")
        if not isinstance(timeout_ms, int) or isinstance(timeout_ms, bool) or timeout_ms <= 0:
            raise ValueError("ptc-runtime-node: timeoutMs must be a positive integer")
        if not isinstance(max_timeout_ms, int) or isinstance(max_timeout_ms, bool) \
                or max_timeout_ms <= 0:
            raise ValueError("ptc-runtime-node: maxTimeoutMs must be a positive integer")
        if timeout_ms > max_timeout_ms:
            raise ValueError("ptc-runtime-node: timeoutMs must not exceed maxTimeoutMs")
        self._timeout_ms = timeout_ms
        self._max_timeout_ms = max_timeout_ms
        self._max_log_bytes = max_log_bytes
        self._cwd = cwd if cwd is not None else os.getcwd()
        self._inflight: set[int] = set()
        self._lock = threading.Lock()
        self._lost: set[int] = set()

    @property
    def execution_instructions(self) -> str:
        return (
            "Write TypeScript (erasable syntax). Top-level `await` and `return` are "
            "available; the return value becomes the result. Call host functions "
            "through the binding globals. State is retained per owner."
        )

    @property
    def timeout(self) -> dict:
        return {"defaultMs": min(self._timeout_ms, self._max_timeout_ms),
                "maxMs": self._max_timeout_ms}

    @property
    def sandbox_mode(self) -> str | None:
        if self._ctx is None:
            return None
        policy = self._ctx.get("sandboxPolicy")
        if policy is None:
            return None
        return policy.default_mode

    def resolve(self, request: PtcRunRequest) -> PtcRunSpec:
        validate_binding_namespaces(request.bindings)
        cwd = request.cwd if request.cwd is not None else self._cwd
        if not os.path.isabs(cwd):
            raise ValueError("ptc-runtime-node: run requires an absolute cwd")
        if request.timeoutMs is None:
            timeout_ms: int | None = min(self._timeout_ms, self._max_timeout_ms)
        elif request.timeoutMs == 0:
            timeout_ms = None
        else:
            budget = request.timeoutMs
            if not isinstance(budget, int) or isinstance(budget, bool) or budget <= 0 \
                    or budget > self._max_timeout_ms:
                raise ValueError("ptc-runtime-node: run requires a valid resolved timeout")
            timeout_ms = min(budget, self._max_timeout_ms)
        policy = _coerce_sandbox_policy(request.sandboxPolicy)
        if policy is not None:
            root = policy.get("workspaceRoot")
            if isinstance(root, str) and root != "":
                cwd = root
        return PtcRunSpec(
            program=request.program, bindings=list(request.bindings),
            cwd=cwd, timeoutMs=timeout_ms,
            stateOwner=request.stateOwner,
            sandboxPolicy=policy, signal=request.signal)

    def _owner_key(self, owner: Any) -> int:
        return id(owner) if owner is not None else 0

    def _emit_state_lost(self, owner_key: int) -> None:
        if owner_key in self._lost:
            return
        self._lost.add(owner_key)
        if self._ctx is None:
            return
        self._ctx.emit("ptc-runtime/state-lost", {"owner": owner_key})

    async def release(self, owner) -> None:
        self._lost.discard(self._owner_key(owner))
        return None

    async def run(self, spec: PtcRunSpec) -> PtcRunResult:
        owner_key = self._owner_key(spec.stateOwner)
        with self._lock:
            if owner_key in self._inflight:
                raise PtcRuntimeConflict(
                    "ptc-runtime-node: concurrent run for the same stateOwner")
            self._inflight.add(owner_key)
        try:
            return await asyncio.to_thread(self._run_blocking, spec, owner_key)
        finally:
            with self._lock:
                self._inflight.discard(owner_key)

    def _run_blocking(self, spec: PtcRunSpec, owner_key: int) -> PtcRunResult:
        handle = _BindingHost(spec)
        spec_wire = {
            "owner": owner_key,
            "program": spec.program,
            "bindings": [namespace.to_wire() for namespace in spec.bindings],
        }
        argv = [self._node, str(NODE_WORKER)]
        sandbox_meta: PtcRunSandbox | None = None
        policy = _coerce_sandbox_policy(spec.sandboxPolicy)
        if policy is not None:
            mode = policy.get("mode")
            if mode != "danger-full-access":
                provider = None if self._ctx is None else self._ctx.get("sandbox")
                if provider is None:
                    return PtcRunResult(error=PtcRunFailure(
                        "sandbox-unavailable",
                        "ptc-runtime-node requires ctx.sandbox to enforce file policy"))
                try:
                    confined = provider.confine(argv, policy)
                except SandboxUnavailableError as error:
                    return PtcRunResult(error=PtcRunFailure(
                        "sandbox-unavailable", str(error)))
                argv = confined["argv"]
                sandbox_meta = PtcRunSandbox(
                    mode=mode, denied=False, enforcement=confined.get("enforcement"))
        try:
            process = subprocess.Popen(
                argv,
                cwd=spec.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, encoding="utf-8",
                errors="replace", bufsize=1,
                **(_subprocess_flags()),
            )
        except OSError as error:
            self._emit_state_lost(owner_key)
            return PtcRunResult(error=PtcRunFailure(
                "worker-exit", f"Node subprocess failed to start: {error}"))
        try:
            process.stdin.write(json.dumps(spec_wire) + "\n")
            process.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

        abort_flag = {"aborted": False}
        abort_event = getattr(spec.signal, "event", None) if spec.signal is not None else None
        if spec.signal is not None and getattr(spec.signal, "aborted", False):
            abort_flag["aborted"] = True
        controller = threading.Event()
        if abort_event is not None:
            def _watch_abort():
                abort_event.wait()
                abort_flag["aborted"] = True
                controller.set()
            threading.Thread(target=_watch_abort, daemon=True).start()

        deadline = None if spec.timeoutMs is None else spec.timeoutMs / 1000.0
        try:
            result = _collect(process, handle, abort_flag, controller, deadline,
                              self._max_log_bytes)
            if process.poll() is None:
                _terminate(process)
            if result.error is not None and result.error.kind in (
                    "worker-exit", "protocol", "abort"):
                self._emit_state_lost(owner_key)
            if sandbox_meta is not None:
                result.sandbox = sandbox_meta
            return result
        finally:
            for stream in (process.stdin, process.stdout, process.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except (OSError, ValueError):
                    pass


def install_ptc_runtime_node(ctx, *, node_bin: str | None = None, **options) -> NodeTypeScriptPtcRuntime:
    """装配 TypeScript PTC 轨。Node 缺失即抛 PtcNodeUnavailable，不降级 Python。"""
    existing = getattr(ctx, "_miniharness_ptc_runtime", None)
    if existing is not None:
        return existing
    runtime = NodeTypeScriptPtcRuntime(node_bin=node_bin, ctx=ctx, **options)
    ctx.provide("ptcRuntime", runtime)
    ctx._miniharness_ptc_runtime = runtime
    return runtime
