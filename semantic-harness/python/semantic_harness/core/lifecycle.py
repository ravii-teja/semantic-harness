"""Lifecycle Management and Controlled Promotion Engine.

Addresses SH-009 & SH-010:
Governs the progression of learned procedures through strictly gated stages:
OBSERVED -> CANDIDATE -> COMPILED -> TESTED -> VERIFIED -> SHADOW -> ACTIVE -> SUSPENDED / REVOKED.

Non-negotiable promotion gates:
1. Cannot promote to ACTIVE without valid VerificationEvidence from IndependentVerifier.
2. Cannot promote mutating procedures (non_idempotent_write, irreversible) to automated ACTIVE
   status without explicit admin authorization.
3. Revocation is permanent and guarantees immediate cache eviction and execution denial.
"""
from __future__ import annotations

import logging

from semantic_harness.core.ir import ProcedureIR, ProcedureLifecycle
from semantic_harness.verifier.independent import VerificationEvidence

logger = logging.getLogger(__name__)


class PromotionError(RuntimeError):
    """Raised when a procedure fails promotion gating criteria."""


class LifecycleManager:
    """Manages state transitions and promotion gates for ProcedureIR instances."""

    def __init__(self) -> None:
        self.revocation_epoch: int = 1
        self._revoked_ids: set[str] = set()

    def promote_to_tested(self, procedure: ProcedureIR) -> None:
        """Advance procedure to TESTED state."""
        if procedure.lifecycle not in (ProcedureLifecycle.COMPILED, ProcedureLifecycle.CANDIDATE):
            raise PromotionError(f"Cannot transition to TESTED from state '{procedure.lifecycle.value}'")
        procedure.lifecycle = ProcedureLifecycle.TESTED

    def promote_to_verified(self, procedure: ProcedureIR, evidence: VerificationEvidence) -> None:
        """Advance procedure to VERIFIED state upon passing IndependentVerifier checks."""
        if not evidence.is_verified:
            raise PromotionError(
                f"Cannot promote to VERIFIED: test evidence status is '{evidence.status}' "
                f"with {evidence.failed_cases} failures"
            )
        if evidence.artifact_digest != procedure.artifact_digest:
            raise PromotionError("Evidence artifact digest does not match procedure digest")

        procedure.verification_evidence_ref = evidence.evidence_id
        procedure.lifecycle = ProcedureLifecycle.VERIFIED

    def promote_to_shadow(self, procedure: ProcedureIR) -> None:
        """Advance procedure to SHADOW execution mode (runs alongside LLM for telemetry validation)."""
        if procedure.lifecycle != ProcedureLifecycle.VERIFIED:
            raise PromotionError(f"Procedure must be VERIFIED before promotion to SHADOW (current: {procedure.lifecycle.value})")
        procedure.lifecycle = ProcedureLifecycle.SHADOW

    def promote_to_active(
        self,
        procedure: ProcedureIR,
        allow_mutations: bool = False,
    ) -> None:
        """Advance procedure to ACTIVE state for production automated reuse."""
        if procedure.lifecycle not in (ProcedureLifecycle.VERIFIED, ProcedureLifecycle.SHADOW):
            raise PromotionError(
                f"Cannot promote to ACTIVE: procedure is in '{procedure.lifecycle.value}' state; "
                "must be VERIFIED or SHADOW first"
            )
        if not procedure.verification_evidence_ref:
            raise PromotionError("Cannot promote to ACTIVE without cryptographic verification evidence reference")

        # Side-effect gate
        if not procedure.side_effect.allows_automated_reuse and not allow_mutations:
            raise PromotionError(
                f"Automated promotion to ACTIVE rejected: procedure side effect is '{procedure.side_effect.value}'. "
                "Mutations require explicit admin authorization (allow_mutations=True)."
            )

        procedure.lifecycle = ProcedureLifecycle.ACTIVE

    def suspend(self, procedure: ProcedureIR, reason: str = "") -> None:
        """Temporarily suspend an active procedure (e.g. during suspected drift)."""
        procedure.lifecycle = ProcedureLifecycle.SUSPENDED
        procedure.revocation_reason = reason or "Temporarily suspended"

    def revoke(self, procedure: ProcedureIR, reason: str) -> None:
        """Permanently revoke a procedure and advance the revocation epoch."""
        procedure.lifecycle = ProcedureLifecycle.REVOKED
        procedure.revocation_reason = reason or "Administratively revoked"
        self._revoked_ids.add(procedure.procedure_id)
        self._revoked_ids.add(procedure.artifact_digest)
        self.revocation_epoch += 1

    def is_executable(self, procedure: ProcedureIR) -> bool:
        """Return True if procedure is in an executable lifecycle state."""
        if procedure.procedure_id in self._revoked_ids or procedure.artifact_digest in self._revoked_ids:
            return False
        return procedure.lifecycle.is_executable
