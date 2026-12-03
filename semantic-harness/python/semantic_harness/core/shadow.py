"""Shadow Verification & Auto-Promotion Loop (Observe -> Compile -> Shadow -> Promote).

Provides zero-risk procedural verification in live traffic:
1. A procedure starts in COMPILED / SHADOW state.
2. Live requests still execute the primary LLM/handler and return its trusted result.
3. In shadow mode, the compiled ProcedureIR runs on the same inputs, compares
   outputs against the live response, and records equivalence evidence.
4. Once `min_shadow_passes` consecutive equivalences are observed (with 0 drift),
   LifecycleManager promotes the procedure to ACTIVE for 0-token warm-path bypass.
5. Any mismatch during SHADOW or ACTIVE suspends/revokes the procedure immediately.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from semantic_harness.compiler.trace_compiler import TrajectoryCompiler
from semantic_harness.core.ir import ProcedureIR, ProcedureLifecycle
from semantic_harness.core.lifecycle import LifecycleManager
from semantic_harness.verifier.independent import IndependentVerifier, TestCase

logger = logging.getLogger(__name__)


@dataclass
class ShadowObservation:
    """Result of a single shadow comparison run."""
    procedure_id: str
    inputs: dict[str, Any]
    matched: bool
    latency_ms: float
    shadow_output: Any = None
    live_output: Any = None
    error: str | None = None
    promoted: bool = False
    timestamp: float = field(default_factory=time.time)


class ShadowVerificationRunner:
    """Coordinates shadow verification and lifecycle promotion of ProcedureIRs."""

    def __init__(
        self,
        compiler: TrajectoryCompiler | None = None,
        verifier: IndependentVerifier | None = None,
        lifecycle: LifecycleManager | None = None,
        min_shadow_passes: int = 2,
        comparator: Callable[[Any, Any], bool] | None = None,
    ) -> None:
        self.compiler = compiler or TrajectoryCompiler()
        self.verifier = verifier or IndependentVerifier(compiler=self.compiler)
        self.lifecycle = lifecycle or LifecycleManager()
        self.min_shadow_passes = max(1, min_shadow_passes)
        self.comparator = comparator or self._default_compare
        self._lock = threading.RLock()
        self._pass_counts: dict[str, int] = {}
        self._observations: dict[str, list[ShadowObservation]] = {}

    @staticmethod
    def _default_compare(shadow_out: Any, live_out: Any) -> bool:
        """Compare shadow and live outputs structurally."""
        if hasattr(live_out, "model_dump"):
            live_out = live_out.model_dump()
        if hasattr(shadow_out, "model_dump"):
            shadow_out = shadow_out.model_dump()
        return shadow_out == live_out

    def observe_and_verify(
        self,
        procedure: ProcedureIR,
        inputs: dict[str, Any],
        live_output: Any,
        tool_dispatcher: Callable[[str, dict[str, Any]], Any] | None = None,
        allow_mutations: bool = False,
    ) -> ShadowObservation:
        """Run compiled procedure in shadow against live_output and advance lifecycle if verified."""
        t0 = time.perf_counter()
        shadow_out: Any = None
        err: str | None = None
        matched = False

        try:
            shadow_out = self.compiler.execute_plan(
                ir=procedure,
                inputs=inputs,
                tool_dispatcher=tool_dispatcher,
            )
            matched = self.comparator(shadow_out, live_output)
            if not matched:
                err = f"Shadow output diverged from live output: shadow={shadow_out!r} live={live_output!r}"
        except Exception as exc:  # noqa: BLE001
            err = f"Shadow execution error: {exc}"
            matched = False

        latency_ms = (time.perf_counter() - t0) * 1000.0
        promoted = False

        with self._lock:
            pid = procedure.procedure_id
            if matched:
                self._pass_counts[pid] = self._pass_counts.get(pid, 0) + 1
                if (
                    self._pass_counts[pid] >= self.min_shadow_passes
                    and procedure.lifecycle != ProcedureLifecycle.ACTIVE
                ):
                    try:
                        # Generate cryptographic VerificationEvidence from shadow test case
                        evidence = self.verifier.verify(
                            procedure=procedure,
                            test_suite=[
                                TestCase(
                                    inputs=inputs,
                                    expected_output=lambda out, target=live_output: self.comparator(out, target),
                                )
                            ],
                            tool_dispatcher=tool_dispatcher,
                        )
                        if evidence.is_verified:
                            if procedure.lifecycle == ProcedureLifecycle.VERIFIED:
                                self.lifecycle.promote_to_shadow(procedure)
                            if procedure.side_effect.allows_automated_reuse or allow_mutations:
                                self.lifecycle.promote_to_active(procedure, allow_mutations=allow_mutations)
                                promoted = procedure.lifecycle == ProcedureLifecycle.ACTIVE
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("Shadow promotion skipped for '%s': %s", pid, exc)
            else:
                self._pass_counts[pid] = 0
                if procedure.lifecycle in (ProcedureLifecycle.ACTIVE, ProcedureLifecycle.SHADOW):
                    self.lifecycle.suspend(procedure, reason=err or "Shadow verification mismatch")

            obs = ShadowObservation(
                procedure_id=pid,
                inputs=inputs,
                matched=matched,
                latency_ms=latency_ms,
                shadow_output=shadow_out,
                live_output=live_output,
                error=err,
                promoted=promoted,
            )
            self._observations.setdefault(pid, []).append(obs)
            return obs

    def get_observations(self, procedure_id: str | None = None) -> list[ShadowObservation]:
        with self._lock:
            if procedure_id is None:
                out: list[ShadowObservation] = []
                for obs_list in self._observations.values():
                    out.extend(obs_list)
                return out
            return list(self._observations.get(procedure_id, []))
