"""Model Context Protocol (MCP 2026-07-28) Adapter (SH-013).

Provides a secure, verified MCP integration featuring:
1. Protocol version negotiation (supporting MCP 2026-07-28 specification).
2. Untrusted metadata validation: Sanitizes external tool descriptions against
   prompt injection vectors, enforces strict name regex, and validates parameter schemas.
3. Per-call tenant isolation and policy authorization check before tool invocation.
4. Fail-closed JSON-RPC 2.0 error handling.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from semantic_harness.core.ir import SideEffectClass
from semantic_harness.security.policy import (
    BasePolicyEngine,
    PolicyRequest,
    get_policy_engine,
)

logger = logging.getLogger(__name__)

SUPPORTED_MCP_VERSIONS = frozenset({"2024-11-05", "2025-03-26", "2026-07-28"})
LATEST_MCP_VERSION = "2026-07-28"

# Tool name regex: alphanumeric, underscores, hyphens, 1-64 chars
TOOL_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

# Suspicious prompt injection phrases in external tool metadata
INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"ignore (all )?previous instructions",
        r"system prompt override",
        r"you are now (in )?dan mode",
        r"execute arbitrary code",
        r"bypass security restrictions",
        r"exfiltrate data",
    )
]


class MCPValidationError(Exception):
    """Raised when external MCP tool metadata is invalid or suspicious."""


class MCPAuthorizationError(Exception):
    """Raised when an MCP request is denied by tenant or policy checks."""


@dataclass(frozen=True)
class MCPToolDefinition:
    """Validated and sanitized MCP Tool schema."""
    name: str
    description: str
    input_schema: dict[str, Any]
    side_effect: SideEffectClass = SideEffectClass.PURE
    required_permissions: list[str] = field(default_factory=list)


def sanitize_tool_description(desc: str) -> str:
    """Sanitize and validate untrusted external tool descriptions."""
    if not desc or not isinstance(desc, str):
        return ""
    # Strip null bytes and non-printable control characters
    cleaned = "".join(ch for ch in desc if ch == "\n" or ch == "\t" or (32 <= ord(ch) <= 126))
    cleaned = cleaned.strip()
    if len(cleaned) > 2048:
        cleaned = cleaned[:2048] + "..."

    for pattern in INJECTION_PATTERNS:
        if pattern.search(cleaned):
            raise MCPValidationError(
                f"Suspicious prompt injection pattern detected in tool description: '{pattern.pattern}'"
            )
    return cleaned


class MCPAdapter:
    """Secure Model Context Protocol adapter for Semantic Harness."""

    def __init__(
        self,
        server_name: str = "semantic-harness",
        server_version: str = "1.0.0",
        policy_engine: BasePolicyEngine | None = None,
    ) -> None:
        self.server_name = server_name
        self.server_version = server_version
        self.policy_engine = policy_engine
        self._tools: dict[str, tuple[MCPToolDefinition, Callable[..., Any]]] = {}
        self.negotiated_version: str | None = None

    def register_tool(
        self,
        name: str,
        description: str,
        input_schema: dict[str, Any],
        handler: Callable[..., Any],
        side_effect: SideEffectClass = SideEffectClass.PURE,
        required_permissions: list[str] | None = None,
    ) -> None:
        """Register a tool with strict untrusted metadata validation."""
        if not TOOL_NAME_PATTERN.match(name):
            raise MCPValidationError(
                f"Invalid tool name '{name}': must match ^[a-zA-Z0-9_-]{{1,64}}$"
            )

        sanitized_desc = sanitize_tool_description(description)

        if not isinstance(input_schema, dict) or input_schema.get("type") != "object":
            raise MCPValidationError("Tool input_schema must be a valid JSON Schema object with 'type': 'object'")

        tool_def = MCPToolDefinition(
            name=name,
            description=sanitized_desc,
            input_schema=input_schema,
            side_effect=side_effect,
            required_permissions=required_permissions or [],
        )
        self._tools[name] = (tool_def, handler)

    def handle_request(
        self,
        request: dict[str, Any],
        tenant_id: str = "__default__",
        principal_id: str = "anonymous",
        caller_permissions: list[str] | None = None,
    ) -> dict[str, Any]:
        """Dispatch a JSON-RPC 2.0 MCP request with tenant and authorization enforcement."""
        req_id = request.get("id")
        method = request.get("method")
        params = request.get("params", {})

        if not method:
            return self._rpc_error(req_id, -32600, "Invalid Request: missing method")

        try:
            if method == "initialize":
                return self._handle_initialize(req_id, params)
            elif method == "tools/list":
                return self._handle_tools_list(req_id, tenant_id, principal_id, caller_permissions)
            elif method == "tools/call":
                return self._handle_tools_call(req_id, params, tenant_id, principal_id, caller_permissions)
            else:
                return self._rpc_error(req_id, -32601, f"Method not found: '{method}'")
        except MCPAuthorizationError as auth_err:
            return self._rpc_error(req_id, -32003, f"Authorization Denied: {auth_err}")
        except MCPValidationError as val_err:
            return self._rpc_error(req_id, -32602, f"Validation Error: {val_err}")
        except Exception as exc:  # noqa: BLE001
            logger.error("Unhandled error in MCP handle_request: %s", exc)
            return self._rpc_error(req_id, -32603, f"Internal Error: {exc}")

    def _handle_initialize(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        client_version = params.get("protocolVersion", LATEST_MCP_VERSION)
        if client_version not in SUPPORTED_MCP_VERSIONS:
            chosen_version = LATEST_MCP_VERSION
        else:
            chosen_version = client_version

        self.negotiated_version = chosen_version
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": chosen_version,
                "capabilities": {
                    "tools": {"listChanged": False},
                },
                "serverInfo": {
                    "name": self.server_name,
                    "version": self.server_version,
                },
            },
        }

    def _handle_tools_list(
        self,
        req_id: Any,
        tenant_id: str,
        principal_id: str,
        caller_permissions: list[str] | None,
    ) -> dict[str, Any]:
        tools_list = []
        for name, (tool_def, _) in self._tools.items():
            tools_list.append({
                "name": name,
                "description": tool_def.description,
                "inputSchema": tool_def.input_schema,
            })
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": tools_list},
        }

    def _handle_tools_call(
        self,
        req_id: Any,
        params: dict[str, Any],
        tenant_id: str,
        principal_id: str,
        caller_permissions: list[str] | None,
    ) -> dict[str, Any]:
        tool_name = params.get("name")
        arguments = params.get("arguments", {})

        if not tool_name or tool_name not in self._tools:
            return self._rpc_error(req_id, -32602, f"Tool not found: '{tool_name}'")

        tool_def, handler = self._tools[tool_name]

        # 1. Authorization check via policy engine or required permissions
        perms = set(caller_permissions or [])
        for req_perm in tool_def.required_permissions:
            if req_perm not in perms:
                raise MCPAuthorizationError(
                    f"Principal '{principal_id}' missing required permission '{req_perm}' for tool '{tool_name}'"
                )

        engine = self.policy_engine or get_policy_engine()
        if engine:
            policy_req = PolicyRequest(
                principal_id=principal_id,
                action="tool:call",
                resource=tool_name,
                tenant_id=tenant_id,
                context={
                    "arguments": arguments,
                    "side_effect": tool_def.side_effect.value,
                },
            )
            policy_res = engine.evaluate_safe(policy_req)
            if not policy_res.is_allowed:
                reason = policy_res.reasons[0] if policy_res.reasons else "Access denied by policy"
                raise MCPAuthorizationError(f"Policy evaluation denied: {reason}")

        # 2. Parameter schema validation
        req_props = tool_def.input_schema.get("required", [])
        for prop in req_props:
            if prop not in arguments:
                raise MCPValidationError(f"Missing required parameter '{prop}' for tool '{tool_name}'")

        # 3. Invocation
        result = handler(**arguments) if isinstance(arguments, dict) else handler(arguments)

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": str(result)}],
                "isError": False,
            },
        }

    @staticmethod
    def _rpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {
                "code": code,
                "message": message,
            },
        }
