"""Tests for SH-006 (Procedure IR), SH-007 (Trajectory Compiler), SH-008 (Independent Verifier),
SH-009 (Lifecycle State Machine), and SH-010 (Side-Effect Safety).

Validates:
1. TrajectoryCompiler converts an agent trace into typed ProcedureIR with parameter induction.
2. The compiled ProcedureIR executes successfully on UNSEEN parameter inputs (not response replay).
3. IndependentVerifier tests holdout inputs and gates promotion with VerificationEvidence.
4. LifecycleManager enforces sequential lifecycle promotion:
   COMPILED -> TESTED -> VERIFIED -> SHADOW -> ACTIVE.
5. Mutations (non_idempotent_write) are rejected from automated ACTIVE promotion without override.
6. Revocation permanently disables execution.
"""
from __future__ import annotations

import pytest

from semantic_harness.compiler.trace_compiler import AgentTrace, TraceStep, TrajectoryCompiler
from semantic_harness.core.ir import (
    ProcedureIR,
    ProcedureLifecycle,
    SideEffectClass,
)
from semantic_harness.core.lifecycle import LifecycleManager, PromotionError
from semantic_harness.verifier.independent import IndependentVerifier, TestCase


class TestTrajectoryCompilerAndGeneralization:
    def test_trace_parameter_induction_and_unseen_execution(self) -> None:
        """Verify that a trace is compiled into a generalized plan that runs on UNSEEN parameters."""
        compiler = TrajectoryCompiler()

        # Step 1: Simulate a recorded agent trace for Invoice line validation
        # The agent previously ran on invoice "INV-001" with base amount 100 and tax_rate 0.05
        trace = AgentTrace(
            trace_id="tr_1001",
            task_intent="calculate_invoice_tax_and_total",
            inputs={"invoice_id": "INV-001", "base_amount": 100, "tax_rate": 0.05},
            steps=[
                TraceStep(
                    id="step_fetch_data",
                    action_type="tool_call",
                    tool_name="invoice_fetcher",
                    tool_args={"id": "INV-001"},
                    output={"items": [50, 50], "currency": "USD"},
                    side_effect=SideEffectClass.READ,
                ),
                TraceStep(
                    id="step_compute_total",
                    action_type="code_execution",
                    code="""
tax = params['base_amount'] * params['tax_rate']
total = params['base_amount'] + tax
result = {"invoice_id": params['invoice_id'], "tax": tax, "total": total}
""",
                    output={"invoice_id": "INV-001", "tax": 5.0, "total": 105.0},
                    side_effect=SideEffectClass.PURE,
                ),
            ],
            final_output={"invoice_id": "INV-001", "tax": 5.0, "total": 105.0},
        )

        # Step 2: Compile trace to ProcedureIR
        ir = compiler.compile(trace, procedure_id="proc_invoice_tax")
        assert ir.procedure_id == "proc_invoice_tax"
        assert ir.parameters == ["base_amount", "invoice_id", "tax_rate"]
        assert len(ir.steps) == 2
        assert ir.artifact_digest.startswith("sha256:")

        # Step 3: Mock tool dispatcher for the invoice_fetcher tool
        def mock_dispatcher(tool_ref: str, args: dict) -> dict:
            if tool_ref == "invoice_fetcher":
                return {"id": args.get("id"), "status": "fetched"}
            raise ValueError(f"Unknown tool: {tool_ref}")

        # Step 4: Execute on an UNSEEN input: invoice "INV-999" with base_amount 500 and tax_rate 0.20
        # This was NEVER in the trace cache!
        unseen_inputs = {
            "invoice_id": "INV-999",
            "base_amount": 500,
            "tax_rate": 0.20,
        }

        output = compiler.execute_plan(ir, unseen_inputs, tool_dispatcher=mock_dispatcher)

        # Assert correct generalized execution on unseen parameters without LLM
        assert output["invoice_id"] == "INV-999"
        assert output["tax"] == 100.0
        assert output["total"] == 600.0


class TestIndependentVerificationAndLifecycle:
    def _create_sample_procedure(self, side_effect: SideEffectClass = SideEffectClass.PURE) -> ProcedureIR:
        compiler = TrajectoryCompiler()
        trace = AgentTrace(
            trace_id="tr_2001",
            task_intent="sum_multiplication",
            inputs={"a": 3, "b": 4},
            steps=[
                TraceStep(
                    id="step_mult",
                    action_type="code_execution",
                    code="result = params['a'] * params['b']",
                    output=12,
                    side_effect=side_effect,
                )
            ],
            final_output=12,
        )
        return compiler.compile(trace, procedure_id="proc_mult")

    def test_independent_verifier_success(self) -> None:
        procedure = self._create_sample_procedure()
        verifier = IndependentVerifier()

        test_suite = [
            TestCase(inputs={"a": 2, "b": 5}, expected_output=10),
            TestCase(inputs={"a": 10, "b": 10}, expected_output=100),
            TestCase(inputs={"a": 0, "b": 99}, expected_output=0),
            TestCase(inputs={"a": -3, "b": 4}, expected_output=-12),
        ]

        evidence = verifier.verify(procedure, test_suite)
        assert evidence.is_verified is True
        assert evidence.passed_cases == 4
        assert evidence.failed_cases == 0
        assert procedure.lifecycle == ProcedureLifecycle.VERIFIED
        assert procedure.verification_evidence_ref == evidence.evidence_id

    def test_independent_verifier_failure_blocks_promotion(self) -> None:
        procedure = self._create_sample_procedure()
        verifier = IndependentVerifier()

        # Holdout case with wrong expected output simulating a broken compiler or hallucination
        test_suite = [
            TestCase(inputs={"a": 2, "b": 5}, expected_output=9999),  # Will fail
        ]

        evidence = verifier.verify(procedure, test_suite)
        assert evidence.is_verified is False
        assert evidence.failed_cases == 1
        assert procedure.lifecycle != ProcedureLifecycle.VERIFIED

        # Attempt to promote to ACTIVE with failed evidence must raise PromotionError
        lifecycle = LifecycleManager()
        with pytest.raises(PromotionError, match="Cannot promote to VERIFIED"):
            lifecycle.promote_to_verified(procedure, evidence)

    def test_full_lifecycle_progression_and_revocation(self) -> None:
        procedure = self._create_sample_procedure()
        verifier = IndependentVerifier()
        lifecycle = LifecycleManager()

        test_suite = [
            TestCase(inputs={"a": 1, "b": 2}, expected_output=2),
            TestCase(inputs={"a": 6, "b": 7}, expected_output=42),
        ]
        evidence = verifier.verify(procedure, test_suite)

        # 1. Promote to VERIFIED
        lifecycle.promote_to_verified(procedure, evidence)
        assert procedure.lifecycle == ProcedureLifecycle.VERIFIED

        # 2. Promote to SHADOW
        lifecycle.promote_to_shadow(procedure)
        assert procedure.lifecycle == ProcedureLifecycle.SHADOW
        assert lifecycle.is_executable(procedure) is True

        # 3. Promote to ACTIVE
        lifecycle.promote_to_active(procedure)
        assert procedure.lifecycle == ProcedureLifecycle.ACTIVE
        assert lifecycle.is_executable(procedure) is True

        # 4. Suspend
        lifecycle.suspend(procedure, reason="Observing error rate spike")
        assert procedure.lifecycle == ProcedureLifecycle.SUSPENDED
        assert lifecycle.is_executable(procedure) is False

        # 5. Revoke
        lifecycle.revoke(procedure, reason="Security deprecation")
        assert procedure.lifecycle == ProcedureLifecycle.REVOKED
        assert lifecycle.is_executable(procedure) is False
        assert lifecycle.revocation_epoch > 1

    def test_mutations_require_explicit_authorization(self) -> None:
        # Procedure with side-effect = NON_IDEMPOTENT_WRITE
        procedure = self._create_sample_procedure(side_effect=SideEffectClass.NON_IDEMPOTENT_WRITE)
        verifier = IndependentVerifier()
        lifecycle = LifecycleManager()

        evidence = verifier.verify(
            procedure,
            [TestCase(inputs={"a": 2, "b": 3}, expected_output=6)],
        )
        lifecycle.promote_to_verified(procedure, evidence)

        # Attempting automated promotion without allow_mutations=True must be rejected
        with pytest.raises(PromotionError, match="Mutations require explicit admin authorization"):
            lifecycle.promote_to_active(procedure, allow_mutations=False)

        # Explicit admin authorization allows promotion
        lifecycle.promote_to_active(procedure, allow_mutations=True)
        assert procedure.lifecycle == ProcedureLifecycle.ACTIVE
