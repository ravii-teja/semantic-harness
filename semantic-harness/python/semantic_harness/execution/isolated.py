"""Isolated Execution Engine for Semantic Harness.

Addresses SH-001 + Phase 3 OS/Resource Hardening:
1. Process-level isolation (separate `python -I` process, no shared object graph).
2. Hard process group termination (SIGTERM -> SIGKILL) on timeout.
3. Clean-room environment scrubbing (ambient secrets stripped by default).
4. `SandboxPolicy` resource bounds: POSIX rlimits (CPU, memory, open files),
   outbound socket/network blocking (`allow_network=False`), bounded output caps,
   plus optional `macos_sandbox` (`sandbox-exec`) and `docker` container backends.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


class SandboxUnavailableError(RuntimeError):
    """Raised fail-closed when a requested isolation backend cannot be launched."""


# Sensitive environment prefixes to scrub by default from untrusted executions
SENSITIVE_ENV_PREFIXES = (
    "AWS_",
    "GCP_",
    "AZURE_",
    "GOOGLE_",
    "OPENAI_",
    "ANTHROPIC_",
    "SEMANTIC_HARNESS_",
    "GITHUB_",
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "KEY",
)


@dataclass(frozen=True)
class SandboxPolicy:
    """Resource and security boundaries enforced on isolated executions."""
    max_memory_mb: int = 512
    max_cpu_seconds: int = 10
    max_open_files: int = 64
    max_output_bytes: int = 65536
    allow_network: bool = False
    backend: str = "subprocess"  # "subprocess" | "macos_sandbox" | "docker"
    docker_image: str = "python:3.12-slim"


# Standard safe runner script executed inside the isolated subprocess
_RUNNER_SCRIPT = """
import sys
import json
import io
import time
import traceback
from contextlib import redirect_stdout, redirect_stderr

def _apply_policy(policy):
    # 1. Apply POSIX resource limits where supported
    try:
        import resource
        cpu = int(policy.get("max_cpu_seconds", 0) or 0)
        if cpu > 0:
            try:
                resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
            except Exception:
                pass
        mem_mb = int(policy.get("max_memory_mb", 0) or 0)
        if mem_mb > 0:
            mem_bytes = mem_mb * 1024 * 1024
            for lim_name in ("RLIMIT_AS", "RLIMIT_DATA"):
                lim = getattr(resource, lim_name, None)
                if lim is not None:
                    try:
                        soft, hard = resource.getrlimit(lim)
                        new_hard = min(hard, mem_bytes) if hard > 0 else mem_bytes
                        resource.setrlimit(lim, (min(mem_bytes, new_hard), new_hard))
                    except Exception:
                        pass
        nofile = int(policy.get("max_open_files", 0) or 0)
        if nofile > 0:
            try:
                soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
                target = min(hard, max(nofile, 32)) if hard > 0 else max(nofile, 32)
                resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard if hard > 0 else target))
            except Exception:
                pass
    except ImportError:
        pass

    # 2. Block outbound networking when allow_network is False
    if not policy.get("allow_network", False):
        import socket
        def _blocked_network(*args, **kwargs):
            raise PermissionError("SandboxPolicy violation: outbound network access is disabled")
        socket.socket = _blocked_network
        socket.create_connection = _blocked_network

def main():
    if len(sys.argv) < 3:
        sys.exit(2)

    code_path = sys.argv[1]
    input_path = sys.argv[2]

    with open(code_path, "r", encoding="utf-8") as f:
        code_str = f.read()

    with open(input_path, "r", encoding="utf-8") as f:
        input_data = json.load(f)

    policy = input_data.get("policy", {})
    _apply_policy(policy)

    # Prepare execution namespace
    exec_globals = {
        "__name__": "__main__",
        "inputs": input_data.get("inputs", {}),
        "params": input_data.get("params", {}),
    }
    for _k, _v in input_data.get("inputs", {}).items():
        if _k not in ("inputs", "params"):
            exec_globals[_k] = _v

    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    return_val = None
    error_str = None
    start_t = time.perf_counter()

    try:
        with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
            try:
                compiled = compile(code_str, "<isolated_exec>", "eval")
                return_val = eval(compiled, exec_globals)
            except SyntaxError:
                compiled = compile(code_str, "<isolated_exec>", "exec")
                exec(compiled, exec_globals)
                if "result" in exec_globals:
                    return_val = exec_globals["result"]
                elif "output" in exec_globals:
                    return_val = exec_globals["output"]
    except Exception:
        error_str = traceback.format_exc()

    elapsed_ms = (time.perf_counter() - start_t) * 1000
    max_out = int(policy.get("max_output_bytes", 65536) or 65536)
    out_stdout = stdout_buf.getvalue()[:max_out]
    out_stderr = stderr_buf.getvalue()[:max_out]

    try:
        json.dumps(return_val)
        safe_return = return_val
    except Exception:
        safe_return = str(return_val) if return_val is not None else None

    exported_locals = {}
    for _k, _v in exec_globals.items():
        if _k.startswith("_") or _k in ("__name__", "inputs", "params"):
            continue
        try:
            json.dumps(_v)
            exported_locals[_k] = _v
        except Exception:
            pass

    output_packet = {
        "stdout": out_stdout,
        "stderr": out_stderr,
        "error": error_str,
        "return_value": safe_return,
        "execution_time_ms": elapsed_ms,
        "success": error_str is None,
        "locals": exported_locals,
    }
    sys.stdout.write("__SH_RESULT_START__" + json.dumps(output_packet) + "__SH_RESULT_END__")

if __name__ == "__main__":
    main()
"""


@dataclass
class IsolatedExecutionResult:
    """Result of an isolated process execution."""
    code: str
    stdout: str
    stderr: str
    error: str | None
    return_value: Any
    execution_time_ms: float
    success: bool
    timed_out: bool = False
    exit_code: int = 0
    locals: dict[str, Any] | None = None
    backend: str = "subprocess"

    @property
    def output(self) -> str:
        """Combined stdout and stderr."""
        return self.stdout + (f"\n{self.stderr}" if self.stderr else "")

    @property
    def value(self) -> Any:
        return self.return_value


class IsolatedExecutor:
    """Hardened execution sandbox running code in an isolated child process or container."""

    def __init__(
        self,
        default_timeout: float = 5.0,
        scrub_env: bool = True,
        python_executable: str | None = None,
        allowed_env_vars: tuple[str, ...] = ("PATH", "PYTHONPATH", "TMPDIR", "TEMP", "TMP"),
        policy: SandboxPolicy | None = None,
    ) -> None:
        self.default_timeout = default_timeout
        self.scrub_env = scrub_env
        self.python_executable = python_executable or sys.executable
        self.allowed_env_vars = allowed_env_vars
        self.policy = policy or SandboxPolicy()

    def _build_clean_env(self, custom_env: dict[str, str] | None = None) -> dict[str, str]:
        """Produce an environment dict stripped of host credentials and sensitive keys."""
        if not self.scrub_env:
            clean = dict(os.environ)
        else:
            clean = {}
            for k, v in os.environ.items():
                if k in self.allowed_env_vars:
                    clean[k] = v
                elif any(k.upper().startswith(p) for p in SENSITIVE_ENV_PREFIXES) or any(
                    s in k.upper() for s in ("SECRET", "TOKEN", "PASSWORD", "AUTH")
                ):
                    continue
                else:
                    clean[k] = v

        if custom_env:
            clean.update(custom_env)
        return clean

    def _build_command(
        self,
        runner_file: str,
        code_file: str,
        input_file: str,
        tmpdir: str,
        active_policy: SandboxPolicy,
    ) -> list[str]:
        backend = active_policy.backend
        if backend == "subprocess":
            return [self.python_executable, "-I", runner_file, code_file, input_file]

        if backend == "macos_sandbox":
            if platform.system() != "Darwin" or not shutil.which("sandbox-exec"):
                raise SandboxUnavailableError("macOS 'sandbox-exec' backend is unavailable on this host")
            deny_net = "" if active_policy.allow_network else "(deny network*)"
            profile = f"(version 1)(allow default){deny_net}"
            return ["sandbox-exec", "-p", profile, self.python_executable, "-I", runner_file, code_file, input_file]

        if backend == "docker":
            if not shutil.which("docker"):
                raise SandboxUnavailableError("Docker CLI is not installed on this host")
            cmd = [
                "docker", "run", "--rm",
                "--read-only",
                f"--memory={active_policy.max_memory_mb}m",
                "-v", f"{tmpdir}:/sandbox:ro",
            ]
            if not active_policy.allow_network:
                cmd.extend(["--network", "none"])
            cmd.extend([
                active_policy.docker_image,
                "python", "-I", "/sandbox/runner.py", "/sandbox/task.py", "/sandbox/input.json",
            ])
            return cmd

        raise SandboxUnavailableError(f"Unsupported sandbox backend: '{backend}'")

    def execute(
        self,
        code: str,
        timeout: float | None = None,
        inputs: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        custom_env: dict[str, str] | None = None,
        policy: SandboxPolicy | None = None,
    ) -> IsolatedExecutionResult:
        """Execute code in an isolated sandbox with hard timeout, rlimits, and secret scrubbing."""
        active_policy = policy or self.policy
        timeout_val = timeout if timeout is not None else self.default_timeout
        env = self._build_clean_env(custom_env)

        with tempfile.TemporaryDirectory(prefix="sh_sandbox_") as tmpdir:
            runner_file = os.path.join(tmpdir, "runner.py")
            code_file = os.path.join(tmpdir, "task.py")
            input_file = os.path.join(tmpdir, "input.json")

            with open(runner_file, "w", encoding="utf-8") as f:
                f.write(_RUNNER_SCRIPT)

            with open(code_file, "w", encoding="utf-8") as f:
                f.write(code)

            with open(input_file, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "inputs": inputs or {},
                        "params": params or {},
                        "policy": {
                            "max_memory_mb": active_policy.max_memory_mb,
                            "max_cpu_seconds": active_policy.max_cpu_seconds,
                            "max_open_files": active_policy.max_open_files,
                            "max_output_bytes": active_policy.max_output_bytes,
                            "allow_network": active_policy.allow_network,
                        },
                    },
                    f,
                )

            cmd = self._build_command(runner_file, code_file, input_file, tmpdir, active_policy)

            start_t = time.perf_counter()
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env=env,
                    cwd=tmpdir,
                    text=True,
                    start_new_session=True,
                )
            except Exception as e:  # noqa: BLE001
                return IsolatedExecutionResult(
                    code=code,
                    stdout="",
                    stderr=str(e),
                    error=f"SubprocessSpawnError: {e}",
                    return_value=None,
                    execution_time_ms=0.0,
                    success=False,
                    exit_code=-1,
                    backend=active_policy.backend,
                )

            timed_out = False
            raw_stdout = ""
            raw_stderr = ""

            try:
                raw_stdout, raw_stderr = proc.communicate(timeout=timeout_val)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    if hasattr(os, "killpg") and hasattr(os, "getpgid"):
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    else:
                        proc.kill()
                except Exception:  # noqa: BLE001
                    with contextlib.suppress(Exception):
                        proc.kill()
                proc.communicate()

            elapsed_ms = (time.perf_counter() - start_t) * 1000

            if timed_out:
                return IsolatedExecutionResult(
                    code=code,
                    stdout="",
                    stderr=f"Execution timed out and process was killed after {timeout_val:.1f}s",
                    error=f"TimeoutError: Execution exceeded {timeout_val:.1f}s limit",
                    return_value=None,
                    execution_time_ms=elapsed_ms,
                    success=False,
                    timed_out=True,
                    exit_code=-signal.SIGKILL if hasattr(signal, "SIGKILL") else -9,
                    backend=active_policy.backend,
                )

            if "__SH_RESULT_START__" in raw_stdout and "__SH_RESULT_END__" in raw_stdout:
                prefix, rest = raw_stdout.split("__SH_RESULT_START__", 1)
                packet_json, suffix = rest.split("__SH_RESULT_END__", 1)
                try:
                    packet = json.loads(packet_json)
                    return IsolatedExecutionResult(
                        code=code,
                        stdout=packet.get("stdout", "") + prefix + suffix,
                        stderr=packet.get("stderr", "") + raw_stderr,
                        error=packet.get("error"),
                        return_value=packet.get("return_value"),
                        execution_time_ms=packet.get("execution_time_ms", elapsed_ms),
                        success=packet.get("success", False),
                        timed_out=False,
                        exit_code=proc.returncode,
                        locals=packet.get("locals"),
                        backend=active_policy.backend,
                    )
                except Exception as parse_err:  # noqa: BLE001
                    return IsolatedExecutionResult(
                        code=code,
                        stdout=raw_stdout,
                        stderr=raw_stderr,
                        error=f"PacketParseError: {parse_err}",
                        return_value=None,
                        execution_time_ms=elapsed_ms,
                        success=False,
                        exit_code=proc.returncode,
                        backend=active_policy.backend,
                    )
            else:
                return IsolatedExecutionResult(
                    code=code,
                    stdout=raw_stdout,
                    stderr=raw_stderr,
                    error=raw_stderr.strip() or f"Process exited with code {proc.returncode}",
                    return_value=None,
                    execution_time_ms=elapsed_ms,
                    success=proc.returncode == 0,
                    exit_code=proc.returncode,
                    backend=active_policy.backend,
                )
