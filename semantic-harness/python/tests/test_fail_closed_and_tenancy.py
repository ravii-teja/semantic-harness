"""Tests for SH-002 (Fail-Closed Preconditions) & SH-003 (Tenant Enforcement & Revocation).

Validates:
1. Missing schema context when required by procedure -> strictly denied (fail-closed).
2. Missing tool signatures when required by procedure -> strictly denied (fail-closed).
3. Altered or missing tool versions -> strictly denied.
4. Missing required environment keys -> strictly denied.
5. Cross-tenant lookup/execution is denied (tenant A procedure cannot be retrieved by tenant B).
6. Missing tenant context on tenant-scoped procedure -> strictly denied.
7. Missing caller permissions -> strictly denied.
8. Mutating side-effects (non_idempotent_write, irreversible) -> automated reuse denied.
9. Revocation: once a procedure is revoked, stale cache lookup immediately fails.
"""
from __future__ import annotations

from semantic_harness.memory.procedural import (
    ProceduralMemory,
    ReuseStatus,
)


class TestFailClosedPreconditions:
    def test_missing_schema_fingerprint_fails_closed(self) -> None:
        mem = ProceduralMemory()
        intent = "extract_invoice_total"
        mem.compile(
            intent=intent,
            trajectory={"total": 100.0},
            schema_fingerprint="sha256:inv_v1_schema_abc",
            min_success_count=1,
        )
        mem.record_success(intent)

        # Lookup with NO schema fingerprint provided -> must FAIL CLOSED
        proc, exp = mem.explain_lookup(intent=intent, schema_fingerprint=None)
        assert proc is None
        assert exp.status in (ReuseStatus.SCHEMA_MISMATCH, ReuseStatus.MISSING_REQUIRED_CONTEXT)
        assert "Missing required schema fingerprint" in (exp.rejection_reason or "")

        # Lookup with MATCHING schema fingerprint -> succeeds
        proc, exp = mem.explain_lookup(intent=intent, schema_fingerprint="sha256:inv_v1_schema_abc")
        assert proc is not None
        assert exp.status == ReuseStatus.REUSED

    def test_missing_tool_signatures_fails_closed(self) -> None:
        mem = ProceduralMemory()
        intent = "query_analytics_db"
        mem.compile(
            intent=intent,
            trajectory={"rows": 42},
            tool_signatures={"sql_engine": "v2.1.0"},
            min_success_count=1,
        )
        mem.record_success(intent)

        # Lookup without tool_signatures -> fails closed
        proc, exp = mem.explain_lookup(intent=intent, tool_signatures=None)
        assert proc is None
        assert exp.status in (ReuseStatus.TOOL_VERSION_MISMATCH, ReuseStatus.MISSING_REQUIRED_CONTEXT)
        assert "Missing required tool signatures" in (exp.rejection_reason or "")

        # Lookup with altered tool signature -> fails
        proc, exp = mem.explain_lookup(intent=intent, tool_signatures={"sql_engine": "v2.2.0-breaking"})
        assert proc is None
        assert exp.status == ReuseStatus.TOOL_VERSION_MISMATCH

        # Lookup with correct tool signature -> succeeds
        proc, exp = mem.explain_lookup(intent=intent, tool_signatures={"sql_engine": "v2.1.0"})
        assert proc is not None
        assert exp.status == ReuseStatus.REUSED

    def test_missing_environment_keys_fails_closed(self) -> None:
        mem = ProceduralMemory()
        intent = "render_latex_math"
        mem.compile(
            intent=intent,
            trajectory={"latex": "\\sum x"},
            env_keys=["PANDOC_PATH", "MATHJAX_KEY"],
            min_success_count=1,
        )
        mem.record_success(intent)

        # Lookup without available_env -> fails closed
        proc, exp = mem.explain_lookup(intent=intent, available_env=None)
        assert proc is None
        assert exp.status in (ReuseStatus.ENVIRONMENT_MISMATCH, ReuseStatus.MISSING_REQUIRED_CONTEXT)

        # Lookup with partial env -> fails
        proc, exp = mem.explain_lookup(intent=intent, available_env={"PANDOC_PATH": "/usr/bin/pandoc"})
        assert proc is None
        assert exp.status == ReuseStatus.ENVIRONMENT_MISMATCH

        # Lookup with full env -> succeeds
        proc, exp = mem.explain_lookup(
            intent=intent,
            available_env={"PANDOC_PATH": "/usr/bin/pandoc", "MATHJAX_KEY": "yes"},
        )
        assert proc is not None
        assert exp.status == ReuseStatus.REUSED


class TestTenantEnforcementAndRevocation:
    def test_cross_tenant_isolation(self) -> None:
        mem = ProceduralMemory()
        intent = "get_financial_kpi"
        mem.compile(
            intent=intent,
            trajectory={"revenue": "$1.2M"},
            tenant_id="tenant_acme",
            min_success_count=1,
        )
        mem.record_success(intent)

        # Attempt to access from rival tenant -> DENIED
        proc, exp = mem.explain_lookup(intent=intent, tenant_id="tenant_globex")
        assert proc is None
        assert exp.status == ReuseStatus.TENANT_MISMATCH
        assert "Cross-tenant access denied" in (exp.rejection_reason or "")

        # Attempt to access with no tenant specified -> DENIED
        proc, exp = mem.explain_lookup(intent=intent, tenant_id=None)
        assert proc is None
        assert exp.status == ReuseStatus.TENANT_MISMATCH

        # Access with legitimate tenant -> ALLOWED
        proc, exp = mem.explain_lookup(intent=intent, tenant_id="tenant_acme")
        assert proc is not None
        assert exp.status == ReuseStatus.REUSED

    def test_missing_permissions_denies_reuse(self) -> None:
        mem = ProceduralMemory()
        intent = "export_customer_pii"
        mem.compile(
            intent=intent,
            trajectory={"status": "exported"},
            required_permissions=["pii:export", "audit:log"],
            min_success_count=1,
        )
        mem.record_success(intent)

        # Caller has only read permission -> denied
        proc, exp = mem.explain_lookup(
            intent=intent,
            caller_permissions={"pii:read"},
        )
        assert proc is None
        assert exp.status == ReuseStatus.PERMISSION_DENIED
        assert "Caller lacks required permission" in (exp.rejection_reason or "")

        # Caller has both required permissions -> allowed
        proc, exp = mem.explain_lookup(
            intent=intent,
            caller_permissions={"pii:export", "audit:log", "dashboard:view"},
        )
        assert proc is not None
        assert exp.status == ReuseStatus.REUSED

    def test_mutating_side_effects_denied_automated_reuse(self) -> None:
        mem = ProceduralMemory()
        intent = "charge_credit_card"
        mem.compile(
            intent=intent,
            trajectory={"transaction_id": "tx_999"},
            side_effect_class="non_idempotent_write",
            min_success_count=1,
        )
        mem.record_success(intent)

        # Non-idempotent mutation must never be blindly reused
        proc, exp = mem.explain_lookup(intent=intent)
        assert proc is None
        assert exp.status == ReuseStatus.SIDE_EFFECT_DENIED
        assert "Automated reuse denied" in (exp.rejection_reason or "")

    def test_revocation_denies_stale_cache_execution(self) -> None:
        mem = ProceduralMemory()
        intent = "deploy_cloud_service"
        mem.compile(
            intent=intent,
            trajectory={"status": "deployed"},
            min_success_count=1,
        )
        mem.record_success(intent)

        # Validated and reusable initially
        proc, exp = mem.explain_lookup(intent=intent)
        assert proc is not None
        assert exp.status == ReuseStatus.REUSED

        # Revoke the procedure due to security advisory
        revoked = mem.revoke(intent, reason="CVE-2026-9999 vulnerability in container base")
        assert revoked is True

        # Subsequent lookup must immediately FAIL with REVOKED status
        proc, exp = mem.explain_lookup(intent=intent)
        assert proc is None
        assert exp.status == ReuseStatus.REVOKED
        assert "CVE-2026-9999" in (exp.rejection_reason or "")
