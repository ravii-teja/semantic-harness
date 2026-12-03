"""Tests for OpenTelemetry SDK bridge, SandboxPolicy hardening, CLI doctor/init/replay, and Dashboard CRUD."""
from __future__ import annotations

import io
import json
import os
import tempfile

import pytest

from semantic_harness.cli import main as cli_main
from semantic_harness.execution.isolated import IsolatedExecutor, SandboxPolicy, SandboxUnavailableError
from semantic_harness.memory.procedural import ProceduralMemory
from semantic_harness.telemetry.tracing import GenAIAttributes, SemanticTracer
from semantic_harness.visualization.dashboard import DashboardHandler, DashboardServer


def test_otel_sdk_bridge_records_real_genai_spans() -> None:
    otel_trace = pytest.importorskip("opentelemetry.trace")
    otel_sdk_trace = pytest.importorskip("opentelemetry.sdk.trace")
    otel_sdk_export = pytest.importorskip("opentelemetry.sdk.trace.export")
    otel_in_memory = pytest.importorskip("opentelemetry.sdk.trace.export.in_memory_span_exporter")

    exporter = otel_in_memory.InMemorySpanExporter()
    provider = otel_sdk_trace.TracerProvider()
    provider.add_span_processor(otel_sdk_export.SimpleSpanProcessor(exporter))
    otel_trace.set_tracer_provider(provider)

    tracer = SemanticTracer(service_name="test-otel-bridge", use_otel_sdk=True)
    with tracer.span("procedural.step") as sp:
        sp.record_procedural_decision(
            reused=True,
            procedure_id="proc_abc",
            tenant_id="tenant_1",
            side_effect="pure",
            status="reused",
            tokens_bypassed=320,
            cost_avoided_usd=0.002,
        )

    finished = exporter.get_finished_spans()
    assert any(s.name == "procedural.step" for s in finished)
    otel_span = next(s for s in finished if s.name == "procedural.step")
    assert otel_span.attributes[GenAIAttributes.DECISION_REUSED] is True
    assert otel_span.attributes[GenAIAttributes.PROCEDURE_ID] == "proc_abc"
    assert otel_span.attributes[GenAIAttributes.TOKENS_BYPASSED] == 320


def test_sandbox_policy_blocks_network_and_caps_output() -> None:
    policy = SandboxPolicy(allow_network=False, max_output_bytes=120, max_cpu_seconds=3)
    executor = IsolatedExecutor(default_timeout=3.0, policy=policy)

    net_res = executor.execute("import socket; s = socket.socket(); result = 'ok'")
    assert net_res.success is False
    assert "SandboxPolicy violation" in (net_res.error or "")

    out_res = executor.execute("print('A' * 500); result = 1")
    assert out_res.success is True
    assert len(out_res.stdout) <= 120

    bad_backend = IsolatedExecutor(policy=SandboxPolicy(backend="unknown_backend"))
    try:
        bad_backend.execute("result = 1")
        raise AssertionError("Expected SandboxUnavailableError")
    except SandboxUnavailableError:
        pass


def test_cli_doctor_init_and_replay(capsys) -> None:
    code = cli_main(["doctor", "--json"])
    assert code == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["sandbox_isolated_exec"]["ok"] is True
    assert doc["py_typed"] is True

    code = cli_main(["init", "--template", "mcp"])
    assert code == 0
    init_out = capsys.readouterr().out
    assert "mcpServers" in init_out

    with tempfile.TemporaryDirectory() as tmpdir:
        log_path = os.path.join(tmpdir, "session.jsonl")
        entries = [
            {"intent": "Get sales for North America", "inputs": {"region": "North America"}, "tokens": 500, "output": {"rev": 500}},
            {"intent": "Get sales for Europe", "tokens": 500},
            {"intent": "Get sales for APAC", "tokens": 500},
        ]
        with open(log_path, "w", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")

        code = cli_main(["replay", log_path, "--json"])
        assert code == 0
        rep = json.loads(capsys.readouterr().out)
        assert rep["total_turns"] == 3
        assert rep["projected_cache_hits"] == 2
        assert rep["tokens_bypassed"] == 1000


def _invoke_handler(server: DashboardServer, method: str, path: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
    req_headers = {"Host": "localhost", "Content-Length": str(len(raw_body)), **(headers or {})}
    raw_req = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in req_headers.items()) + "\r\n"

    rfile = io.BytesIO(raw_req.encode("utf-8") + raw_body)
    wfile = io.BytesIO()

    class _FakeSocket:
        def makefile(self, mode: str, *args, **kwargs):
            return rfile if "r" in mode else wfile

        def sendall(self, data: bytes) -> None:
            wfile.write(data)

    DashboardHandler(_FakeSocket(), ("127.0.0.1", 0), server=None, dashboard_server=server)
    raw_resp = wfile.getvalue().decode("utf-8", errors="replace")
    head, _, resp_body = raw_resp.partition("\r\n\r\n")
    status_line = head.splitlines()[0]
    status_code = int(status_line.split()[1])
    return status_code, json.loads(resp_body) if resp_body else {}


def test_dashboard_procedure_crud_endpoints() -> None:
    mem = ProceduralMemory()
    proc = mem.compile(intent="calculate churn", trajectory={"churn": 0.04}, min_success_count=3)
    server = DashboardServer(procedural=mem, api_key="dash-key")

    # Unauthorized blocked
    st, _ = _invoke_handler(server, "GET", "/api/procedures")
    assert st == 401

    auth = {"Authorization": "Bearer dash-key"}
    st, data = _invoke_handler(server, "GET", "/api/procedures", headers=auth)
    assert st == 200
    assert data["count"] == 1

    # Promote
    st, _ = _invoke_handler(server, "POST", "/api/procedures/promote", body={"intent_or_hash": proc.intent_hash}, headers=auth)
    assert st == 200
    assert proc.is_reliable is True

    # Revoke
    st, _ = _invoke_handler(server, "POST", "/api/procedures/revoke", body={"intent_or_hash": proc.intent_hash, "reason": "stale"}, headers=auth)
    assert st == 200
    assert proc.revoked is True

    # Delete
    st, _ = _invoke_handler(server, "DELETE", f"/api/procedures/{proc.intent_hash}", headers=auth)
    assert st == 200
    assert mem.size == 0
