"""Policy Engine Interface and Adapters (SH-011).

Provides deterministic per-call authorization and fail-closed evaluation
for procedures, tools, and memory accesses. Supports:
- Abstract `BasePolicyEngine` with fail-closed safety semantics
- `LocalRulePolicyEngine` for fast, in-process rule evaluation
- `OPAPolicyEngine` for Open Policy Agent (OPA) integration
- `CedarPolicyEngine` for AWS Cedar schema and policy evaluation
"""
from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)


class PolicyDecision(str, Enum):
    """Result of policy evaluation."""
    ALLOW = "allow"
    DENY = "deny"


@dataclass(frozen=True)
class PolicyRequest:
    """Canonical authorization request presented to a policy engine.

    Attributes:
        principal_id: Unique caller or agent identifier.
        principal_type: Category of caller (human, agent, service).
        action: Target action (e.g., "procedure:execute", "tool:call", "memory:lookup").
        resource: Target identifier (procedure ID, tool name, table name).
        tenant_id: Multi-tenant boundary key.
        context: Contextual claims, side effect classification, risk tier, or parameters.
    """
    principal_id: str
    principal_type: str = "human"
    action: str = "procedure:execute"
    resource: str = "*"
    tenant_id: str = "__default__"
    context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PolicyEvaluationResult:
    """Outcome of a policy evaluation."""
    decision: PolicyDecision
    reasons: list[str] = field(default_factory=list)
    matched_policies: list[str] = field(default_factory=list)
    evaluation_time_ms: float = 0.0

    @property
    def is_allowed(self) -> bool:
        return self.decision == PolicyDecision.ALLOW


class BasePolicyEngine(ABC):
    """Abstract base class for authorization policy engines.

    Implementations must enforce fail-closed evaluation: any uncaught
    exception or ambiguous state MUST resolve to PolicyDecision.DENY.
    """

    @abstractmethod
    def evaluate(self, request: PolicyRequest) -> PolicyEvaluationResult:
        """Evaluate authorization request against loaded policies."""
        ...

    def evaluate_safe(self, request: PolicyRequest) -> PolicyEvaluationResult:
        """Fail-closed wrapper around evaluate(). Never raises."""
        t0 = time.perf_counter()
        try:
            return self.evaluate(request)
        except Exception as exc:  # noqa: BLE001
            elapsed = (time.perf_counter() - t0) * 1000
            logger.error("Policy evaluation failed closed: %s", exc)
            return PolicyEvaluationResult(
                decision=PolicyDecision.DENY,
                reasons=[f"FailClosedPolicyError: evaluation failed ({exc})"],
                evaluation_time_ms=elapsed,
            )


@dataclass
class PolicyRule:
    """A deterministic in-process rule."""
    name: str
    effect: PolicyDecision
    condition: Callable[[PolicyRequest], bool]
    description: str = ""


class LocalRulePolicyEngine(BasePolicyEngine):
    """In-memory, deterministic policy engine with explicit rule evaluation.

    Rules are evaluated in insertion order. An explicit DENY rule match
    immediately denies access. If no rules match, the default decision applies.
    """

    def __init__(self, default_decision: PolicyDecision = PolicyDecision.DENY) -> None:
        self.default_decision = default_decision
        self._rules: list[PolicyRule] = []

    def add_rule(
        self,
        name: str,
        effect: PolicyDecision,
        condition: Callable[[PolicyRequest], bool],
        description: str = "",
    ) -> None:
        self._rules.append(PolicyRule(name=name, effect=effect, condition=condition, description=description))

    def evaluate(self, request: PolicyRequest) -> PolicyEvaluationResult:
        t0 = time.perf_counter()
        reasons: list[str] = []
        matched: list[str] = []

        for rule in self._rules:
            if rule.condition(request):
                matched.append(rule.name)
                if rule.effect == PolicyDecision.DENY:
                    reasons.append(f"Denied by rule '{rule.name}': {rule.description or 'explicit forbid'}")
                    elapsed = (time.perf_counter() - t0) * 1000
                    return PolicyEvaluationResult(
                        decision=PolicyDecision.DENY,
                        reasons=reasons,
                        matched_policies=matched,
                        evaluation_time_ms=elapsed,
                    )
                if rule.effect == PolicyDecision.ALLOW:
                    reasons.append(f"Permitted by rule '{rule.name}'")
                    elapsed = (time.perf_counter() - t0) * 1000
                    return PolicyEvaluationResult(
                        decision=PolicyDecision.ALLOW,
                        reasons=reasons,
                        matched_policies=matched,
                        evaluation_time_ms=elapsed,
                    )

        # Default fallback
        elapsed = (time.perf_counter() - t0) * 1000
        fallback_reason = f"No rule matched; resolved to default {self.default_decision.value}"
        return PolicyEvaluationResult(
            decision=self.default_decision,
            reasons=[fallback_reason],
            matched_policies=matched,
            evaluation_time_ms=elapsed,
        )


class OPAPolicyEngine(BasePolicyEngine):
    """Policy engine adapter for Open Policy Agent (OPA).

    Sends JSON requests to an OPA REST endpoint or evaluates locally.
    Enforces fail-closed semantics on any network or serialization error.
    """

    def __init__(
        self,
        endpoint_url: str = "http://localhost:8181/v1/data/semantic_harness/authz",
        timeout_seconds: float = 2.0,
    ) -> None:
        self.endpoint_url = endpoint_url
        self.timeout_seconds = timeout_seconds

    def evaluate(self, request: PolicyRequest) -> PolicyEvaluationResult:
        t0 = time.perf_counter()
        payload = {
            "input": {
                "principal": request.principal_id,
                "principal_type": request.principal_type,
                "action": request.action,
                "resource": request.resource,
                "tenant_id": request.tenant_id,
                "context": request.context,
            }
        }

        # In production environments without live OPA server, fail-closed safely
        try:
            import urllib.request
            req_data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                self.endpoint_url,
                data=req_data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                result = data.get("result", {})
                allow = bool(result.get("allow", False))
                elapsed = (time.perf_counter() - t0) * 1000
                decision = PolicyDecision.ALLOW if allow else PolicyDecision.DENY
                reasons = result.get("reasons", ["OPA decision evaluated"])
                return PolicyEvaluationResult(
                    decision=decision,
                    reasons=reasons,
                    matched_policies=["opa_remote"],
                    evaluation_time_ms=elapsed,
                )
        except Exception as exc:  # noqa: BLE001
            elapsed = (time.perf_counter() - t0) * 1000
            return PolicyEvaluationResult(
                decision=PolicyDecision.DENY,
                reasons=[f"OPA request failed, fail-closed: {exc}"],
                matched_policies=[],
                evaluation_time_ms=elapsed,
            )


class CedarPolicyEngine(BasePolicyEngine):
    """Policy engine adapter for Cedar policy language.

    Formats authorization requests into Cedar-compliant entity schemas:
    principal: User::"<principal_id>"
    action: Action::"<action>"
    resource: Resource::"<resource>"
    context: { ... }
    """

    def __init__(self, cedar_client: Any = None) -> None:
        self.cedar_client = cedar_client

    def evaluate(self, request: PolicyRequest) -> PolicyEvaluationResult:
        t0 = time.perf_counter()
        if self.cedar_client is None:
            # Standalone validator: fail-closed if Cedar engine runtime is unconfigured
            elapsed = (time.perf_counter() - t0) * 1000
            return PolicyEvaluationResult(
                decision=PolicyDecision.DENY,
                reasons=["Cedar engine runtime client is not configured (fail-closed)"],
                evaluation_time_ms=elapsed,
            )

        try:
            cedar_req = {
                "principal": f"{request.principal_type.capitalize()}::\"{request.principal_id}\"",
                "action": f"Action::\"{request.action}\"",
                "resource": f"Resource::\"{request.resource}\"",
                "context": request.context,
            }
            res = self.cedar_client.is_authorized(cedar_req)
            elapsed = (time.perf_counter() - t0) * 1000
            is_allow = res.get("decision", "").lower() == "allow"
            return PolicyEvaluationResult(
                decision=PolicyDecision.ALLOW if is_allow else PolicyDecision.DENY,
                reasons=res.get("diagnostics", {}).get("reasons", []),
                matched_policies=res.get("diagnostics", {}).get("policies", []),
                evaluation_time_ms=elapsed,
            )
        except Exception as exc:  # noqa: BLE001
            elapsed = (time.perf_counter() - t0) * 1000
            return PolicyEvaluationResult(
                decision=PolicyDecision.DENY,
                reasons=[f"Cedar evaluation error (fail-closed): {exc}"],
                evaluation_time_ms=elapsed,
            )


# Global active policy engine (optional, default None allows backward-compatible RBAC)
_ACTIVE_POLICY_ENGINE: BasePolicyEngine | None = None


def get_policy_engine() -> BasePolicyEngine | None:
    """Get the currently configured global policy engine."""
    return _ACTIVE_POLICY_ENGINE


def set_policy_engine(engine: BasePolicyEngine | None) -> None:
    """Set the active global policy engine."""
    global _ACTIVE_POLICY_ENGINE
    _ACTIVE_POLICY_ENGINE = engine
