"""Tests for SH-011 Policy Engine interface and adapters."""
from __future__ import annotations

from semantic_harness.memory.procedural import ProceduralMemory, ReuseStatus
from semantic_harness.security.policy import (
    BasePolicyEngine,
    CedarPolicyEngine,
    LocalRulePolicyEngine,
    OPAPolicyEngine,
    PolicyDecision,
    PolicyEvaluationResult,
    PolicyRequest,
)


def test_local_rule_policy_engine_allow_and_deny():
    engine = LocalRulePolicyEngine(default_decision=PolicyDecision.DENY)

    # Deny non-production access to finance tenant
    engine.add_rule(
        name="deny_guest_finance",
        effect=PolicyDecision.DENY,
        condition=lambda req: req.tenant_id == "finance" and req.principal_type == "guest",
        description="Guests cannot execute in finance tenant",
    )

    # Allow operator
    engine.add_rule(
        name="allow_operator",
        effect=PolicyDecision.ALLOW,
        condition=lambda req: req.principal_type == "operator",
    )

    # Test denied request
    req1 = PolicyRequest(
        principal_id="alice",
        principal_type="guest",
        action="procedure:execute",
        resource="proc_123",
        tenant_id="finance",
    )
    res1 = engine.evaluate_safe(req1)
    assert not res1.is_allowed
    assert res1.decision == PolicyDecision.DENY
    assert "deny_guest_finance" in res1.matched_policies

    # Test allowed request
    req2 = PolicyRequest(
        principal_id="bob",
        principal_type="operator",
        action="procedure:execute",
        resource="proc_123",
        tenant_id="finance",
    )
    res2 = engine.evaluate_safe(req2)
    assert res2.is_allowed
    assert res2.decision == PolicyDecision.ALLOW
    assert "allow_operator" in res2.matched_policies

    # Test unhandled request falls back to default DENY
    req3 = PolicyRequest(
        principal_id="charlie",
        principal_type="human",
        action="procedure:execute",
        resource="proc_123",
        tenant_id="marketing",
    )
    res3 = engine.evaluate_safe(req3)
    assert not res3.is_allowed
    assert res3.decision == PolicyDecision.DENY
    assert "default deny" in res3.reasons[0].lower()


def test_policy_engine_fail_closed_on_exception():
    class BrokenPolicyEngine(BasePolicyEngine):
        def evaluate(self, request: PolicyRequest) -> PolicyEvaluationResult:
            raise RuntimeError("Database connection timed out or policy syntax corrupted")

    broken = BrokenPolicyEngine()
    req = PolicyRequest(principal_id="admin", action="procedure:execute")
    res = broken.evaluate_safe(req)

    # Must fail closed: DENY
    assert res.decision == PolicyDecision.DENY
    assert not res.is_allowed
    assert "FailClosedPolicyError" in res.reasons[0]


def test_cedar_policy_engine():
    # Unconfigured client must fail-closed safely
    unconfigured = CedarPolicyEngine(cedar_client=None)
    req = PolicyRequest(principal_id="admin", action="procedure:execute")
    res = unconfigured.evaluate_safe(req)
    assert res.decision == PolicyDecision.DENY
    assert "not configured" in res.reasons[0]

    # Mocked Cedar client
    class MockCedarClient:
        def is_authorized(self, cedar_req):
            if "admin" in cedar_req["principal"]:
                return {"decision": "ALLOW", "diagnostics": {"policies": ["policy0"]}}
            return {"decision": "DENY", "diagnostics": {"reasons": ["Forbidden by policy1"]}}

    cedar = CedarPolicyEngine(cedar_client=MockCedarClient())
    allow_req = PolicyRequest(principal_id="admin", principal_type="user")
    res_allow = cedar.evaluate_safe(allow_req)
    assert res_allow.is_allowed
    assert res_allow.decision == PolicyDecision.ALLOW

    deny_req = PolicyRequest(principal_id="intern", principal_type="user")
    res_deny = cedar.evaluate_safe(deny_req)
    assert not res_deny.is_allowed
    assert res_deny.decision == PolicyDecision.DENY


def test_opa_policy_engine_fail_closed():
    # Attempting to query an unreachable OPA endpoint fails closed cleanly
    opa = OPAPolicyEngine(endpoint_url="http://127.0.0.1:59999/v1/data/bad", timeout_seconds=0.1)
    req = PolicyRequest(principal_id="alice", action="procedure:execute")
    res = opa.evaluate_safe(req)
    assert res.decision == PolicyDecision.DENY
    assert not res.is_allowed
    assert "fail-closed" in res.reasons[0].lower()


def test_procedural_memory_with_policy_engine():
    memory = ProceduralMemory()
    memory.compile(
        intent="extract invoices",
        trajectory=[{"tool": "fetch_invoices"}],
        tenant_id="tenant_acme",
        confidence=1.0,
        min_success_count=1,
    )
    # Simulate a successful execution count so reliability passes
    h = memory._hash_intent("extract invoices")
    memory._cache[h].success_count = 5

    # Policy engine denying access for guest
    policy_engine = LocalRulePolicyEngine(default_decision=PolicyDecision.ALLOW)
    policy_engine.add_rule(
        name="deny_guest_extractor",
        effect=PolicyDecision.DENY,
        condition=lambda req: req.context.get("side_effect") == "pure" and req.principal_id == "guest_user",
        description="Guests cannot reuse extraction procedures",
    )

    # 1. Calling as guest should be denied by policy
    proc, expl = memory.explain_lookup(
        intent="extract invoices",
        tenant_id="tenant_acme",
        principal_id="guest_user",
        policy_engine=policy_engine,
    )
    assert proc is None
    assert expl.status == ReuseStatus.PERMISSION_DENIED
    assert "Policy authorization denied" in expl.rejection_reason

    # 2. Calling as authorized user should succeed
    proc2, expl2 = memory.explain_lookup(
        intent="extract invoices",
        tenant_id="tenant_acme",
        principal_id="member_user",
        policy_engine=policy_engine,
    )
    assert proc2 is not None
    assert expl2.status == ReuseStatus.REUSED
