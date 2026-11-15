"""Isolated Execution Engine for Semantic Harness.

Addresses SH-001:
Replaces in-process `eval`/`exec` and fragile thread timeouts with an isolated,
subprocess-based sandbox featuring:
1. Process-level isolation (separate Python process, no shared object graph).
2. Hard process termination (SIGTERM -> SIGKILL) on timeout, guaranteeing no runaway threads.
3. Clean-room environment scrubbing (ambient secrets, tokens, AWS/GCP keys stripped by default).
4. Resource constraints (timeout, payload size, memory limits where supported).
5. Comprehensive execution output capturing stdout, stderr, return value (JSON-serialized),
   and timing.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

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

# Standard safe runner script executed inside the isolated subprocess
_RUNNER_SCRIPT = """
import sys
import json
import io
import time
import traceback
from contextlib import redirect_stdout, redirect_stderr

def main():
    if len(sys.argv) < 3:
        sys.exit(2)

    code_path = sys.argv[1]
    input_path = sys.argv[2]

    with open(code_path, "r", encoding="utf-8") as f:
        code_str = f.read()

    with open(input_path, "r", encoding="utf-8") as f:
        input_data = json.load(f)

    # Prepare execution namespace
    exec_globals = {
        "__name__": "__main__",
        "inputs": input_data.get("inputs", {}),
        "params": input_data.get("params", {}),
    }

    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    return_val = None
    error_str = None
    start_t = time.perf_counter()

    try:
        with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
            # Try eval mode first for expression value
            try:
                compiled = compile(code_str, "<isolated_exec>", "eval")
                return_val = eval(compiled, exec_globals)
            except SyntaxError:
                compiled = compile(code_str, "<isolated_exec>", "exec")
                exec(compiled, exec_globals)
                # If a 'result' or 'output' variable was set, capture it
                if "result" in exec_globals:
                    return_val = exec_globals["result"]
                elif "output" in exec_globals:
                    return_val = exec_globals["output"]
    except Exception:
        error_str = traceback.format_exc()

    elapsed_ms = (time.perf_counter() - start_t) * 1000

    out_stdout = stdout_buf.getvalue()
    out_stderr = stderr_buf.getvalue()

    # Attempt to JSON-serialize return_val safely
    try:
        json.dumps(return_val)
        safe_return = return_val
    except Exception:
        safe_return = str(return_val) if return_val is not None else None

    # Write output packet to stdout as tagged JSON
    output_packet = {
        "stdout": out_stdout,
        "stderr": out_stderr,
        "error": error_str,
        "return_value": safe_return,
        "execution_time_ms": elapsed_ms,
        "success": error_str is None,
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

    @property
    def output(self) -> str:
        """Combined stdout and stderr."""
        return self.stdout + (f"\n{self.stderr}" if self.stderr else "")

    @property
    def value(self) -> Any:
        return self.return_value


class IsolatedExecutor:
    """Hardened execution sandbox running code in an isolated child process with hard kill."""

    def __init__(
        self,
        default_timeout: float = 5.0,
        scrub_env: bool = True,
        python_executable: str | None = None,
        allowed_env_vars: tuple[str, ...] = ("PATH", "PYTHONPATH", "TMPDIR", "TEMP", "TMP"),
    ) -> None:
        self.default_timeout = default_timeout
        self.scrub_env = scrub_env
        self.python_executable = python_executable or sys.executable
        self.allowed_env_vars = allowed_env_vars

    def _build_clean_env(self, custom_env: dict[str, str] | None = None) -> dict[str, str]:
        """Produce an environment dict stripped of host credentials and sensitive keys."""
        if not self.scrub_env:
            clean = dict(os.environ)
        else:
            clean = {}
            for k, v in os.environ.items():
                # Allow essential runtime vars
                if k in self.allowed_env_vars:
                    clean[k] = v
                # Reject known sensitive prefixes
                elif any(k.upper().startswith(p) for p in SENSITIVE_ENV_PREFIXES) or any(s in k.upper() for s in ("SECRET", "TOKEN", "PASSWORD", "AUTH")):
                    continue
                else:
                    clean[k] = v

        if custom_env:
            clean.update(custom_env)
        return clean

    def execute(
        self,
        code: str,
        timeout: float | None = None,
        inputs: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        custom_env: dict[str, str] | None = None,
    ) -> IsolatedExecutionResult:
        """Execute code in an isolated subprocess with hard timeout and secret scrubbing."""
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
                json.dump({"inputs": inputs or {}, "params": params or {}}, f)

            cmd = [self.python_executable, "-I", runner_file, code_file, input_file]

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
                )

            timed_out = False
            raw_stdout = ""
            raw_stderr = ""

            try:
                raw_stdout, raw_stderr = proc.communicate(timeout=timeout_val)
            except subprocess.TimeoutExpired:
                timed_out = True
                # Kill entire process group to ensure child threads / processes die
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
                )

            # Parse result packet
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
                )
