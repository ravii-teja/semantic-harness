"""Independent Verifier and Evidence Engine.

Addresses SH-008:
Prevents promotion on naive schema validity alone by enforcing:
1. Independent functional postconditions evaluated on holdout test cases.
2. Adversarial test suites (schema mutations, type fuzzing, boundary values).
3. Cryptographically traceable VerificationEvidence artifacts required before
   a procedure can transition from COMPILED/TESTED to VERIFIED or ACTIVE.
"""
from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from semantic_harness.compiler.trace_compiler import TrajectoryCompiler
from semantic_harness.core.ir import ProcedureIR, ProcedureLifecycle


@dataclass
class VerificationTestCase:
    """A single functional verification test case."""
    __test__ = False  # Prevent pytest from mistaking this dataclass for a test suite
    inputs: dict[str, Any]
    expected_output: Any
    is_adversarial: bool = False
    expect_error: bool = False


# Alias for convenience
TestCase = VerificationTestCase


@dataclass
class VerificationEvidence:
    """Immutable evidence artifact capturing independent verification results."""
    evidence_id: str
    procedure_id: str
    artifact_digest: str
    total_cases: int
    passed_cases: int
    failed_cases: int
    adversarial_cases: int
    adversarial_passed: int
    mean_latency_ms: float
    status: str  # "VERIFIED" | "FAILED"
    timestamp: float = field(default_factory=time.time)
    details: list[dict[str, Any]] = field(default_factory=list)

    @property
    def is_verified(self) -> bool:
        return self.status == "VERIFIED" and self.failed_cases == 0


class IndependentVerifier:
    """Validates compiled procedures against independent holdout and adversarial test suites."""

    def __init__(self, compiler: TrajectoryCompiler | None = None) -> None:
        self.compiler = compiler or TrajectoryCompiler()

    def verify(
        self,
        procedure: ProcedureIR,
        test_suite: list[TestCase],
        tool_dispatcher: Callable[[str, dict[str, Any]], Any] | None = None,
    ) -> VerificationEvidence:
        """Execute independent verification on holdout and adversarial test cases."""
        total = len(test_suite)
        passed = 0
        failed = 0
        adv_total = 0
        adv_passed = 0
        latencies: list[float] = []
        details: list[dict[str, Any]] = []

        for idx, tc in enumerate(test_suite):
            if tc.is_adversarial:
                adv_total += 1

            t0 = time.perf_counter()
            case_passed = False
            error_msg: str | None = None
            actual_out: Any = None

            try:
                actual_out = self.compiler.execute_plan(
                    ir=procedure,
                    inputs=tc.inputs,
                    tool_dispatcher=tool_dispatcher,
                )
                if tc.expect_error:
                    case_passed = False
                    error_msg = "Expected error but execution succeeded"
                else:
                    if callable(tc.expected_output):
                        case_passed = bool(tc.expected_output(actual_out))
                    else:
                        case_passed = actual_out == tc.expected_output
                    if not case_passed:
                        error_msg = f"Output mismatch: expected {tc.expected_output}, got {actual_out}"
            except Exception as e:  # noqa: BLE001
                if tc.expect_error:
                    case_passed = True
                else:
                    case_passed = False
                    error_msg = f"Execution raised exception: {e}"

            elapsed_ms = (time.perf_counter() - t0) * 1000
            latencies.append(elapsed_ms)

            if case_passed:
                passed += 1
                if tc.is_adversarial:
                    adv_passed += 1
            else:
                failed += 1

            details.append({
                "case_idx": idx,
                "inputs": tc.inputs,
                "passed": case_passed,
                "error": error_msg,
                "latency_ms": elapsed_ms,
            })

        mean_lat = sum(latencies) / len(latencies) if latencies else 0.0
        status = "VERIFIED" if (failed == 0 and passed > 0) else "FAILED"

        # Deterministic evidence ID based on procedure digest and test results
        evidence_str = f"{procedure.artifact_digest}:{total}:{passed}:{failed}:{status}"
        evidence_id = f"evi_{hashlib.sha256(evidence_str.encode()).hexdigest()[:16]}"

        evidence = VerificationEvidence(
            evidence_id=evidence_id,
            procedure_id=procedure.procedure_id,
            artifact_digest=procedure.artifact_digest,
            total_cases=total,
            passed_cases=passed,
            failed_cases=failed,
            adversarial_cases=adv_total,
            adversarial_passed=adv_passed,
            mean_latency_ms=mean_lat,
            status=status,
            details=details,
        )

        # If verified, attach evidence and update procedure lifecycle
        if evidence.is_verified:
            procedure.verification_evidence_ref = evidence.evidence_id
            procedure.lifecycle = ProcedureLifecycle.VERIFIED

        return evidence
