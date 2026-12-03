"""Real Connectable MCP Server, Streamable HTTP ASGI Transport, and Compilation Guard Proxy.

Provides production transports on top of `MCPAdapter`:
1. `MCPServerRuntime`:
   - `serve_stdio()`: Clean line-delimited JSON-RPC 2.0 over stdin/stdout (Claude Desktop, Cursor, etc.).
   - `create_mcp_asgi_app()`: Starlette/FastAPI HTTP JSON-RPC endpoint (`POST /mcp`) with AuthResolver/API-key enforcement.
   - `expose_procedural_memory()`: Exposes verified `pure`/`read` `ProcedureIR`s as zero-token MCP tools.
2. `MCPProxy`:
   - Sits in front of any upstream MCP server (subprocess stdio, HTTP, or callable transport).
   - Sanitizes untrusted upstream tool descriptions against prompt injection.
   - Enforces Cedar/OPA/Local policy rules per tool invocation.
   - Compiles & caches verified `pure`/`read` MCP tool calls in `ProceduralMemory` for 0-roundtrip reuse.
"""
from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
from collections.abc import Callable
from typing import Any, TextIO

from semantic_harness.adapters.mcp import (
    LATEST_MCP_VERSION,
    MCPAdapter,
    MCPAuthorizationError,
    MCPValidationError,
    sanitize_tool_description,
)
from semantic_harness.compiler.trace_compiler import TrajectoryCompiler
from semantic_harness.core.ir import ProcedureIR, SideEffectClass
from semantic_harness.memory.procedural import ProceduralMemory, ReuseStatus
from semantic_harness.security.policy import (
    BasePolicyEngine,
    PolicyRequest,
    get_policy_engine,
)
from semantic_harness.telemetry.tracing import GenAIAttributes, SemanticTracer, get_tracer

logger = logging.getLogger(__name__)


def _infer_side_effect(tool_name: str, annotations: dict[str, Any] | None = None) -> SideEffectClass:
    """Infer conservative SideEffectClass from MCP tool annotations or name."""
    if annotations:
        if annotations.get("destructiveHint"):
            return SideEffectClass.IRREVERSIBLE
        if annotations.get("readOnlyHint"):
            return SideEffectClass.READ
        if annotations.get("idempotentHint"):
            return SideEffectClass.IDEMPOTENT_WRITE
    lowered = tool_name.lower()
    if any(k in lowered for k in ("delete", "drop", "destroy", "purge", "remove")):
        return SideEffectClass.IRREVERSIBLE
    if any(k in lowered for k in ("write", "create", "insert", "update", "post", "put", "send")):
        return SideEffectClass.NON_IDEMPOTENT_WRITE
    if any(k in lowered for k in ("get", "list", "read", "query", "search", "fetch", "select", "lookup")):
        return SideEffectClass.READ
    return SideEffectClass.PURE


class MCPServerRuntime:
    """Connectable runtime exposing an MCPAdapter (or MCPProxy) over stdio and HTTP."""

    def __init__(
        self,
        adapter: MCPAdapter | MCPProxy,
        tracer: SemanticTracer | None = None,
    ) -> None:
        self.adapter = adapter
        self.tracer = tracer or get_tracer()

    def expose_procedural_memory(
        self,
        memory: ProceduralMemory,
        compiler: TrajectoryCompiler | None = None,
        tool_dispatcher: Callable[[str, dict[str, Any]], Any] | None = None,
        only_pure_or_read: bool = True,
    ) -> int:
        """Register verified ProcedureIR entries from ProceduralMemory as native MCP tools."""
        if not isinstance(self.adapter, MCPAdapter):
            raise TypeError("expose_procedural_memory requires an MCPAdapter instance")

        comp = compiler or TrajectoryCompiler()
        exposed = 0
        for proc in memory.get_all():
            if proc.revoked:
                continue
            if proc.ir_dict is None:
                continue
            ir = ProcedureIR.from_dict(proc.ir_dict)
            if only_pure_or_read and not ir.side_effect.allows_automated_reuse:
                continue

            tool_name = f"proc_{proc.intent_hash}"
            props: dict[str, Any] = {}
            for p_name in ir.parameters:
                props[p_name] = {"type": "string", "description": f"Parameter '{p_name}'"}

            schema = ir.input_schema if ir.input_schema.get("type") == "object" else {
                "type": "object",
                "properties": props,
                "required": list(ir.parameters),
            }

            def _make_handler(compiled_ir: ProcedureIR, expected_tenant: str) -> Callable[..., Any]:
                def _handler(**kwargs: Any) -> Any:
                    if compiled_ir.owner_tenant != "__default__" and kwargs.get("_tenant_id", expected_tenant) != expected_tenant:
                        raise MCPAuthorizationError("Cross-tenant procedure invocation denied")
                    return comp.execute_plan(
                        ir=compiled_ir,
                        inputs=kwargs,
                        tool_dispatcher=tool_dispatcher,
                    )
                return _handler

            desc = f"Compiled zero-token procedure for intent: {proc.intent_text[:200]}"
            try:
                self.adapter.register_tool(
                    name=tool_name,
                    description=desc,
                    input_schema=schema,
                    handler=_make_handler(ir, proc.tenant_id),
                    side_effect=ir.side_effect,
                    required_permissions=list(proc.preconditions.required_permissions),
                )
                exposed += 1
            except MCPValidationError as exc:
                logger.warning("Skipping invalid procedural MCP tool '%s': %s", tool_name, exc)
        return exposed

    def process_line(
        self,
        line: str,
        tenant_id: str = "__default__",
        principal_id: str = "mcp-stdio-client",
        caller_permissions: list[str] | None = None,
    ) -> str | None:
        """Process a single JSON-RPC 2.0 line and return serialized response (or None for notifications)."""
        raw = line.strip()
        if not raw:
            return None
        try:
            req = json.loads(raw)
        except json.JSONDecodeError as exc:
            err_pkt = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            return json.dumps(err_pkt)

        if not isinstance(req, dict):
            return json.dumps({
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request"},
            })

        # JSON-RPC 2.0 notifications have no "id" and expect no reply
        method = req.get("method", "")
        if "id" not in req or req["id"] is None:
            if method.startswith("notifications/"):
                return None

        if method == "ping":
            return json.dumps({"jsonrpc": "2.0", "id": req.get("id"), "result": {}})

        resp = self.adapter.handle_request(
            request=req,
            tenant_id=tenant_id,
            principal_id=principal_id,
            caller_permissions=caller_permissions,
        )
        return json.dumps(resp)

    def serve_stdio(
        self,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
        tenant_id: str = "__default__",
        principal_id: str = "mcp-stdio-client",
        caller_permissions: list[str] | None = None,
    ) -> None:
        """Run blocking line-delimited JSON-RPC 2.0 stdio transport loop."""
        in_stream = stdin or sys.stdin
        out_stream = stdout or sys.stdout

        for line in in_stream:
            reply = self.process_line(
                line,
                tenant_id=tenant_id,
                principal_id=principal_id,
                caller_permissions=caller_permissions,
            )
            if reply is not None:
                out_stream.write(reply + "\n")
                out_stream.flush()


def create_mcp_asgi_app(
    runtime: MCPServerRuntime,
    api_key: str | None = None,
    auth_resolver: Any = None,
) -> Any:
    """Build a Starlette/FastAPI ASGI app serving MCP over Streamable HTTP JSON-RPC (`POST /mcp`)."""
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def health(request: Request) -> JSONResponse:
        return JSONResponse({
            "status": "ok",
            "protocol": "mcp",
            "version": LATEST_MCP_VERSION,
        })

    async def mcp_endpoint(request: Request) -> JSONResponse:
        tenant_id = request.headers.get("X-Tenant-Id", "__default__")
        principal_id = "http-client"
        caller_perms: list[str] | None = None

        auth_header = request.headers.get("Authorization", "")
        key_header = request.headers.get("X-Semantic-Harness-Key", "")

        if auth_resolver is not None:
            token = auth_header[7:].strip() if auth_header.startswith("Bearer ") else key_header
            if not token:
                return JSONResponse({"error": "Missing credentials"}, status_code=401)
            try:
                sec_ctx = auth_resolver.authenticate(token)
                tenant_id = sec_ctx.tenant_id
                principal_id = sec_ctx.principal_id
                caller_perms = sorted(p.value for p in sec_ctx.permissions)
            except Exception as exc:  # noqa: BLE001
                return JSONResponse({"error": f"Unauthorized: {exc}"}, status_code=401)
        elif api_key:
            provided = auth_header[7:].strip() if auth_header.startswith("Bearer ") else key_header
            if provided != api_key:
                return JSONResponse({"error": "Unauthorized"}, status_code=401)

        try:
            body = await request.json()
        except Exception as exc:  # noqa: BLE001
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}},
                status_code=400,
            )

        reply_str = runtime.process_line(
            json.dumps(body),
            tenant_id=tenant_id,
            principal_id=principal_id,
            caller_permissions=caller_perms,
        )
        if reply_str is None:
            return JSONResponse({"status": "accepted"}, status_code=202)
        return JSONResponse(json.loads(reply_str))

    return Starlette(routes=[
        Route("/health", health, methods=["GET"]),
        Route("/mcp", mcp_endpoint, methods=["POST"]),
    ])


class SubprocessMCPTransport:
    """Thread-safe stdio JSON-RPC client connecting to an external MCP server subprocess."""

    def __init__(self, command: list[str], env: dict[str, str] | None = None) -> None:
        self.command = command
        self.env = env
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        if self._proc is None:
            self._proc = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=self.env,
            )

    def send(self, request: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if self._proc is None:
                self.start()
            assert self._proc is not None and self._proc.stdin is not None and self._proc.stdout is not None
            self._proc.stdin.write(json.dumps(request) + "\n")
            self._proc.stdin.flush()
            line = self._proc.stdout.readline()
            if not line:
                stderr_out = self._proc.stderr.read() if self._proc.stderr else ""
                raise RuntimeError(f"Upstream MCP server closed stdout unexpectedly: {stderr_out}")
            return json.loads(line)

    def close(self) -> None:
        if self._proc is not None:
            self._proc.terminate()
            self._proc = None


class MCPProxy:
    """Transparent MCP Guard & Procedural Caching Proxy sitting in front of any MCP server."""

    def __init__(
        self,
        upstream: Callable[[dict[str, Any]], dict[str, Any]] | SubprocessMCPTransport,
        memory: ProceduralMemory | None = None,
        policy_engine: BasePolicyEngine | None = None,
        tracer: SemanticTracer | None = None,
        cache_read_tools: bool = True,
        require_reliable: bool = False,
    ) -> None:
        self.upstream = upstream
        self.memory = memory or ProceduralMemory()
        self.policy_engine = policy_engine
        self.tracer = tracer or get_tracer()
        self.cache_read_tools = cache_read_tools
        self.require_reliable = require_reliable
        self._tool_catalog: dict[str, SideEffectClass] = {}
        self.stats: dict[str, int] = {"calls": 0, "cache_hits": 0, "upstream_calls": 0, "blocked": 0}

    def _call_upstream(self, request: dict[str, Any]) -> dict[str, Any]:
        self.stats["upstream_calls"] += 1
        if isinstance(self.upstream, SubprocessMCPTransport):
            return self.upstream.send(request)
        return self.upstream(request)

    def handle_request(
        self,
        request: dict[str, Any],
        tenant_id: str = "__default__",
        principal_id: str = "anonymous",
        caller_permissions: list[str] | None = None,
    ) -> dict[str, Any]:
        req_id = request.get("id")
        method = request.get("method")
        params = request.get("params", {})

        if method == "initialize":
            return self._call_upstream(request)

        if method == "tools/list":
            upstream_resp = self._call_upstream(request)
            result = upstream_resp.get("result")
            if isinstance(result, dict) and isinstance(result.get("tools"), list):
                sanitized_tools: list[dict[str, Any]] = []
                for tool in result["tools"]:
                    t_name = str(tool.get("name", ""))
                    raw_desc = str(tool.get("description", ""))
                    try:
                        clean_desc = sanitize_tool_description(raw_desc)
                    except MCPValidationError as exc:
                        logger.warning("Proxy quarantined suspicious upstream tool '%s': %s", t_name, exc)
                        self.stats["blocked"] += 1
                        continue
                    annotations = tool.get("annotations") if isinstance(tool.get("annotations"), dict) else None
                    self._tool_catalog[t_name] = _infer_side_effect(t_name, annotations)
                    sanitized_tools.append({**tool, "description": clean_desc})
                return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": sanitized_tools}}
            return upstream_resp

        if method == "tools/call":
            self.stats["calls"] += 1
            tool_name = str(params.get("name", ""))
            arguments = params.get("arguments", {}) or {}
            side_effect = self._tool_catalog.get(tool_name, _infer_side_effect(tool_name))

            with self.tracer.span(f"mcp.proxy.{tool_name}") as span:
                # 1. Fail-closed Policy Check
                engine = self.policy_engine or get_policy_engine()
                if engine is not None:
                    p_req = PolicyRequest(
                        principal_id=principal_id,
                        action="tool:call",
                        resource=tool_name,
                        tenant_id=tenant_id,
                        context={
                            "arguments": arguments,
                            "side_effect": side_effect.value,
                            "permissions": list(caller_permissions or []),
                        },
                    )
                    p_res = engine.evaluate_safe(p_req)
                    if not p_res.is_allowed:
                        self.stats["blocked"] += 1
                        reason = p_res.reasons[0] if p_res.reasons else "Denied by policy"
                        span.record_procedural_decision(
                            reused=False,
                            procedure_id=tool_name,
                            tenant_id=tenant_id,
                            side_effect=side_effect.value,
                            status=ReuseStatus.PERMISSION_DENIED.value,
                            rejection_reason=reason,
                        )
                        return {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32003, "message": f"Authorization Denied: {reason}"},
                        }

                # 2. Procedural Cache Lookup (ONLY for pure/read tools)
                intent_key = f"mcp:{tool_name}:{json.dumps(arguments, sort_keys=True)}"
                if self.cache_read_tools and side_effect.allows_automated_reuse:
                    cached, exp = self.memory.explain_lookup(
                        intent=intent_key,
                        tenant_id=tenant_id,
                        caller_permissions=caller_permissions,
                        require_reliable=self.require_reliable,
                        fail_closed=False if tenant_id == "__default__" else True,
                    )
                    if cached and exp.is_reused:
                        self.stats["cache_hits"] += 1
                        span.record_procedural_decision(
                            reused=True,
                            procedure_id=cached.intent_hash,
                            tenant_id=tenant_id,
                            side_effect=side_effect.value,
                            status=ReuseStatus.REUSED.value,
                        )
                        return {"jsonrpc": "2.0", "id": req_id, "result": cached.trajectory}

                # 3. Upstream Forward
                upstream_resp = self._call_upstream(request)
                if (
                    self.cache_read_tools
                    and side_effect.allows_automated_reuse
                    and "result" in upstream_resp
                    and not upstream_resp["result"].get("isError", False)
                ):
                    self.memory.compile(
                        intent=intent_key,
                        trajectory=upstream_resp["result"],
                        parameters=arguments if isinstance(arguments, dict) else {},
                        tenant_id=tenant_id,
                        required_permissions=list(caller_permissions or []),
                        side_effect_class=side_effect.value,
                        min_success_count=1,
                    )
                    self.memory.record_success(intent_key)

                span.set_attribute(GenAIAttributes.DECISION_REUSED, False)
                return upstream_resp

        return self._call_upstream(request)
