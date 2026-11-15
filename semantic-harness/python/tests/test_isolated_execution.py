"""Tests for SH-001: Isolated Subprocess Execution Sandbox and Hard Kill.

Validates that:
1. Basic computations execute, return values, and capture stdout/stderr in isolated process.
2. Runaway loops (`while True: pass`, `time.sleep(10)`) are terminated with hard process kill.
3. Host ambient credentials/secrets (AWS, OPENAI, TOKEN, etc.) are stripped from child environment.
4. Child cannot tamper with host process memory, sys.modules, or host globals.
5. PythonREPL with `isolated=True` seamlessly routes to IsolatedExecutor.
"""
from __future__ import annotations

import time

import pytest

from semantic_harness.execution.isolated import IsolatedExecutor
from semantic_harness.execution.repl import PythonREPL


class TestIsolatedExecutor:
    def test_basic_computation_and_return_value(self) -> None:
        executor = IsolatedExecutor(default_timeout=3.0)
        code = "result = sum([1, 2, 3, 4, 5])"
        res = executor.execute(code)
        assert res.success is True
        assert res.return_value == 15
        assert res.timed_out is False
        assert res.exit_code == 0

    def test_stdout_and_stderr_capture(self) -> None:
        executor = IsolatedExecutor(default_timeout=3.0)
        code = """
import sys
print("hello stdout")
sys.stderr.write("hello stderr\\n")
result = 42
"""
        res = executor.execute(code)
        assert res.success is True
        assert "hello stdout" in res.stdout
        assert "hello stderr" in res.stderr
        assert res.return_value == 42

    def test_inputs_and_params_passed(self) -> None:
        executor = IsolatedExecutor(default_timeout=3.0)
        code = "result = inputs['x'] * params['multiplier']"
        res = executor.execute(
            code,
            inputs={"x": 7},
            params={"multiplier": 6},
        )
        assert res.success is True
        assert res.return_value == 42

    def test_hard_timeout_terminates_infinite_loop(self) -> None:
        executor = IsolatedExecutor(default_timeout=0.8)
        # An infinite CPU loop that cannot be killed by Python thread.join
        code = """
while True:
    pass
"""
        t0 = time.perf_counter()
        res = executor.execute(code, timeout=0.8)
        elapsed = time.perf_counter() - t0

        assert res.timed_out is True
        assert res.success is False
        assert "TimeoutError" in (res.error or "")
        # Must terminate promptly (within 2 seconds, not hang forever)
        assert elapsed < 3.0

    def test_hard_timeout_terminates_sleep(self) -> None:
        executor = IsolatedExecutor(default_timeout=0.6)
        code = "import time; time.sleep(10)"
        t0 = time.perf_counter()
        res = executor.execute(code, timeout=0.6)
        elapsed = time.perf_counter() - t0

        assert res.timed_out is True
        assert res.success is False
        assert elapsed < 2.5

    def test_ambient_secrets_are_scrubbed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Set sensitive keys in host environment
        monkeypatch.setenv("OPENAI_API_KEY", "sk-proj-supersecret123")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")
        monkeypatch.setenv("SEMANTIC_HARNESS_TOKEN", "sh_live_token_456")
        monkeypatch.setenv("DATABASE_PASSWORD", "db_super_pass")

        executor = IsolatedExecutor(scrub_env=True)
        code = """
import os
leaked = [
    k for k in os.environ
    if any(p in k for p in ("OPENAI", "AWS", "SEMANTIC_HARNESS", "PASSWORD", "SECRET", "KEY"))
]
result = leaked
"""
        res = executor.execute(code)
        assert res.success is True
        # Child process should see NONE of the sensitive variables
        assert res.return_value == []

    def test_host_memory_cannot_be_tampered(self) -> None:
        executor = IsolatedExecutor(default_timeout=3.0)
        # Attempt to tamper with sys or os in child
        code = """
import sys
sys.host_pwned = True
result = getattr(sys, 'host_pwned', False)
"""
        res = executor.execute(code)
        assert res.success is True
        assert res.return_value is True
        # Verify host process sys was NOT modified
        import sys
        assert not hasattr(sys, "host_pwned")


class TestPythonREPLIsolated:
    def test_repl_with_isolated_mode(self) -> None:
        repl = PythonREPL(isolated=True, timeout=2.0)
        res = repl.execute("x = 10; y = 20; result = x + y")
        assert res.success is True
        assert res.return_value == 30

    def test_repl_isolated_timeout(self) -> None:
        repl = PythonREPL(isolated=True, timeout=0.5)
        res = repl.execute("while True: pass")
        assert res.success is False
        assert "Timeout" in (res.error or "")
