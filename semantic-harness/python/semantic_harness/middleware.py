"""SemanticLayer — the drop-in middleware API for any agent/loop."""
from __future__ import annotations

import contextvars
import functools
import hashlib
import inspect
import json
import time
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from semantic_harness.compiler.trace_compiler import AgentTrace, TraceStep, TrajectoryCompiler
from semantic_harness.core.ir import ProcedureIR, ProcedureLifecycle, SideEffectClass
from semantic_harness.core.lifecycle import LifecycleManager
from semantic_harness.core.shadow import ShadowVerificationRunner
from semantic_harness.memory.procedural import ProceduralMemory, ReuseStatus
from semantic_harness.semantics.c2c import C2CValidator
from semantic_harness.telemetry.metrics import MetricsCollector, get_metrics_collector
from semantic_harness.telemetry.tracing import GenAIAttributes, SemanticTracer, get_tracer

_ACTIVE_TRACE_STEPS: contextvars.ContextVar[list[TraceStep] | None] = contextvars.ContextVar(
    "semantic_harness_active_trace_steps",
    default=None,
)


def record_trace_step(
    action_type: str,
    tool_name: str | None = None,
    tool_args: dict[str, Any] | None = None,
    code: str | None = None,
    output: Any = None,
    side_effect: SideEffectClass = SideEffectClass.PURE,
) -> None:
    """Record a TraceStep into the currently executing @step context, if any."""
    steps = _ACTIVE_TRACE_STEPS.get()
    if steps is not None:
        steps.append(
            TraceStep(
                id=f"step_{len(steps)}",
                action_type=action_type,
                tool_name=tool_name,
                tool_args=tool_args or {},
                code=code,
                output=output,
                side_effect=side_effect,
            )
        )


class SemanticLayer:
    """
    Drop-in semantic middleware for ANY agent framework.

    Wraps functions with:
    1. C2C Pydantic schema validation & retry healing
    2. Parameterized Trajectory Compilation (`ProcedureIR` + `IsolatedExecutor`)
       when trace steps are recorded, or deterministic exact-arg caching otherwise
    3. Optional Shadow Verification before promoting to zero-token ACTIVE execution
    4. Fail-closed tenant, permission, side-effect, and policy enforcement
    5. OpenTelemetry GenAI spans & Prometheus metrics
    """

    def __init__(
        self,
        procedural: ProceduralMemory | None = None,
        compiler: TrajectoryCompiler | None = None,
        lifecycle: LifecycleManager | None = None,
        tracer: SemanticTracer | None = None,
        metrics: MetricsCollector | None = None,
        policy_engine: Any = None,
    ) -> None:
        self.validator = C2CValidator()
        self.procedural = procedural or ProceduralMemory()
        self.compiler = compiler or TrajectoryCompiler()
        self.lifecycle = lifecycle or LifecycleManager()
        self.shadow_runner = ShadowVerificationRunner(compiler=self.compiler, lifecycle=self.lifecycle)
        self.tracer = tracer or get_tracer()
        self.metrics = metrics or get_metrics_collector()
        self.policy_engine = policy_engine
        self._step_stats: dict[str, dict[str, int]] = {}
        self._compiled_irs: dict[str, ProcedureIR] = {}

    @staticmethod
    def _get_schema_fingerprint(schema: type[BaseModel] | None) -> str | None:
        """Compute deterministic hash of a Pydantic schema structure."""
        if not schema:
            return None
        try:
            fields = {
                name: str(f.annotation)
                for name, f in schema.model_fields.items()
            }
            dumped = json.dumps(fields, sort_keys=True)
            return hashlib.sha256(dumped.encode()).hexdigest()[:16]
        except Exception:
            return schema.__name__

    @staticmethod
    def _bind_inputs(fn: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
        """Extract named argument dictionary from a function call."""
        try:
            sig = inspect.signature(fn)
            bound = sig.bind_partial(*args, **kwargs)
            bound.apply_defaults()
            return dict(bound.arguments)
        except Exception:
            return {f"arg_{i}": v for i, v in enumerate(args)} | dict(kwargs)

    def _try_ir_reuse(
        self,
        fn_name: str,
        bound_inputs: dict[str, Any],
        validates: type[BaseModel] | None,
        tool_dispatcher: Callable[[str, dict[str, Any]], Any] | None,
        tenant_id: str,
        caller_permissions: list[str] | None,
        principal_id: str | None,
        shadow_mode: bool,
    ) -> tuple[bool, Any]:
        """Attempt parameterized ProcedureIR execution if an ACTIVE compiled IR exists for fn_name."""
        ir_key = f"ir:{tenant_id}:{fn_name}"
        ir = self._compiled_irs.get(ir_key)
        if ir is None:
            return False, None
        if shadow_mode and ir.lifecycle != ProcedureLifecycle.ACTIVE:
            return False, None
        if not self.lifecycle.is_executable(ir) and ir.lifecycle != ProcedureLifecycle.ACTIVE:
            return False, None

        # Validate lookup invariants in procedural memory as well
        ir_proc, exp = self.procedural.explain_lookup(
            intent=ir_key,
            schema_fingerprint=self._get_schema_fingerprint(validates),
            tenant_id=tenant_id,
            caller_permissions=caller_permissions,
            require_reliable=False,
            fail_closed=True,
            principal_id=principal_id,
            policy_engine=self.policy_engine,
        )
        if not ir_proc or not exp.is_reused:
            return False, None

        try:
            res = self.compiler.execute_plan(
                ir=ir,
                inputs=bound_inputs,
                tool_dispatcher=tool_dispatcher,
                enforce_lifecycle=True,
            )
            if validates and isinstance(res, dict):
                val = self.validator.validate(res, validates)
                if not val.valid:
                    return False, None
                res = val.data
            return True, res
        except Exception:
            return False, None

    def _compile_trace_if_present(
        self,
        fn_name: str,
        steps: list[TraceStep],
        bound_inputs: dict[str, Any],
        result: Any,
        validates: type[BaseModel] | None,
        tenant_id: str,
        caller_permissions: list[str] | None,
        shadow_mode: bool,
        tool_dispatcher: Callable[[str, dict[str, Any]], Any] | None,
    ) -> None:
        """If trace steps were captured during fn execution, compile a parameterized ProcedureIR."""
        if not steps:
            return
        ir_key = f"ir:{tenant_id}:{fn_name}"
        existing_ir = self._compiled_irs.get(ir_key)

        if existing_ir is None:
            out_payload = result.model_dump() if hasattr(result, "model_dump") else result
            trace = AgentTrace(
                trace_id=f"step_{int(time.time() * 1000)}",
                task_intent=fn_name,
                inputs=bound_inputs,
                steps=steps,
                final_output=out_payload,
                tenant_id=tenant_id,
            )
            ir = self.compiler.compile(trace, procedure_id=ir_key)
            if not shadow_mode and ir.side_effect.allows_automated_reuse:
                # Immediately mark active for non-shadow deterministic trajectories
                ir.verification_evidence_ref = f"step_verified_{ir.artifact_digest[:18]}"
                ir.lifecycle = ProcedureLifecycle.VERIFIED
                self.lifecycle.promote_to_active(ir)
            else:
                ir.lifecycle = ProcedureLifecycle.SHADOW
            self._compiled_irs[ir_key] = ir
            self.procedural.compile_ir(
                intent=ir_key,
                ir=ir,
                inputs=bound_inputs,
                schema_fingerprint=self._get_schema_fingerprint(validates),
                min_success_count=1,
            )
            self.procedural.record_success(ir_key)
        elif shadow_mode and existing_ir.lifecycle != ProcedureLifecycle.ACTIVE:
            obs = self.shadow_runner.observe_and_verify(
                procedure=existing_ir,
                inputs=bound_inputs,
                live_output=result,
                tool_dispatcher=tool_dispatcher,
            )
            if obs.promoted:
                self.procedural.promote(ir_key)

    def step(
        self,
        validates: type[BaseModel] | None = None,
        cache: bool = False,
        max_retries: int = 3,
        on_validation_error: Callable[..., Any] | None = None,
        tool_signatures: dict[str, str] | None = None,
        env_keys: list[str] | None = None,
        tenant_id: str = "__default__",
        caller_permissions: list[str] | None = None,
        principal_id: str | None = None,
        side_effect: str = "pure",
        shadow_mode: bool = False,
        tool_dispatcher: Callable[[str, dict[str, Any]], Any] | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Decorator wrapping any sync or async function with C2C validation & procedural compilation."""
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            fn_name = fn.__name__
            self._step_stats[fn_name] = {"calls": 0, "cache_hits": 0, "validations": 0, "failures": 0}
            schema_fp = self._get_schema_fingerprint(validates)

            if inspect.iscoroutinefunction(fn):
                @functools.wraps(fn)
                async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                    t0 = time.perf_counter()
                    self._step_stats[fn_name]["calls"] += 1
                    cache_key = f"{fn_name}:{str(args)}:{str(sorted(kwargs.items()))}"
                    bound_inputs = self._bind_inputs(fn, args, kwargs)

                    with self.tracer.span(f"step.{fn_name}") as span:
                        # 1. Try parameterized ProcedureIR reuse first (handles unseen args!)
                        if cache:
                            ir_hit, ir_val = self._try_ir_reuse(
                                fn_name, bound_inputs, validates, tool_dispatcher,
                                tenant_id, caller_permissions, principal_id, shadow_mode,
                            )
                            if ir_hit:
                                self._step_stats[fn_name]["cache_hits"] += 1
                                self.metrics.record_cache_hit(fn_name)
                                self.metrics.record_step(fn_name, time.perf_counter() - t0, "cache_hit")
                                span.record_procedural_decision(
                                    reused=True,
                                    procedure_id=f"ir:{tenant_id}:{fn_name}",
                                    tenant_id=tenant_id,
                                    side_effect=side_effect,
                                    status=ReuseStatus.REUSED.value,
                                )
                                return ir_val

                        # 2. Exact/semantic fallback lookup
                        if cache and not shadow_mode:
                            cached, explanation = self.procedural.explain_lookup(
                                intent=cache_key,
                                schema_fingerprint=schema_fp,
                                tool_signatures=tool_signatures,
                                tenant_id=tenant_id,
                                caller_permissions=caller_permissions,
                                require_reliable=True,
                                principal_id=principal_id,
                                policy_engine=self.policy_engine,
                            )
                            if cached and explanation.is_reused:
                                self._step_stats[fn_name]["cache_hits"] += 1
                                self.metrics.record_cache_hit(fn_name)
                                self.metrics.record_step(fn_name, time.perf_counter() - t0, "cache_hit")
                                span.record_procedural_decision(
                                    reused=True,
                                    procedure_id=cached.intent_hash,
                                    tenant_id=tenant_id,
                                    side_effect=side_effect,
                                    status=explanation.status.value,
                                )
                                return cached.procedure

                        # 3. Cold execution with active trace capture
                        captured_steps: list[TraceStep] = []
                        token = _ACTIVE_TRACE_STEPS.set(captured_steps)
                        try:
                            result = await fn(*args, **kwargs)
                        finally:
                            _ACTIVE_TRACE_STEPS.reset(token)

                        # 4. C2C schema validation
                        if validates and isinstance(result, dict):
                            self._step_stats[fn_name]["validations"] += 1
                            validation = self.validator.validate(result, validates)

                            if not validation.valid:
                                self._step_stats[fn_name]["failures"] += 1

                                if on_validation_error:
                                    res = on_validation_error(result, validation)
                                    if inspect.isawaitable(res):
                                        return await res
                                    return res

                                for _attempt in range(max_retries):
                                    result = await fn(*args, **kwargs)
                                    if isinstance(result, dict):
                                        validation = self.validator.validate(result, validates)
                                        if validation.valid:
                                            result = validation.data
                                            break
                                else:
                                    raise ValueError(
                                        f"Validation failed after {max_retries} retries:\n"
                                        + "\n".join(validation.errors)
                                    )
                            else:
                                result = validation.data

                        # 5. Compile IR (if traces captured) & procedural cache
                        if cache:
                            self._compile_trace_if_present(
                                fn_name, captured_steps, bound_inputs, result, validates,
                                tenant_id, caller_permissions, shadow_mode, tool_dispatcher,
                            )
                            self.procedural.compile(
                                intent=cache_key,
                                trajectory=result,
                                parameters=bound_inputs,
                                schema_fingerprint=schema_fp,
                                tool_signatures=tool_signatures,
                                env_keys=env_keys,
                                tenant_id=tenant_id,
                                required_permissions=caller_permissions or [],
                                side_effect_class=side_effect,
                                min_confidence=0.8,
                                min_success_count=1 if validates else 3,
                            )
                            self.procedural.record_success(cache_key)

                        span.set_attribute(GenAIAttributes.DECISION_REUSED, False)
                        self.metrics.record_step(fn_name, time.perf_counter() - t0, "success")
                        self.metrics.set_cache_size(self.procedural.size)
                        return result

                return async_wrapper

            @functools.wraps(fn)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                t0 = time.perf_counter()
                self._step_stats[fn_name]["calls"] += 1
                cache_key = f"{fn_name}:{str(args)}:{str(sorted(kwargs.items()))}"
                bound_inputs = self._bind_inputs(fn, args, kwargs)

                with self.tracer.span(f"step.{fn_name}") as span:
                    # 1. Try parameterized ProcedureIR reuse first (handles unseen args!)
                    if cache:
                        ir_hit, ir_val = self._try_ir_reuse(
                            fn_name, bound_inputs, validates, tool_dispatcher,
                            tenant_id, caller_permissions, principal_id, shadow_mode,
                        )
                        if ir_hit:
                            self._step_stats[fn_name]["cache_hits"] += 1
                            self.metrics.record_cache_hit(fn_name)
                            self.metrics.record_step(fn_name, time.perf_counter() - t0, "cache_hit")
                            span.record_procedural_decision(
                                reused=True,
                                procedure_id=f"ir:{tenant_id}:{fn_name}",
                                tenant_id=tenant_id,
                                side_effect=side_effect,
                                status=ReuseStatus.REUSED.value,
                            )
                            return ir_val

                    # 2. Exact/semantic fallback lookup
                    if cache and not shadow_mode:
                        cached, explanation = self.procedural.explain_lookup(
                            intent=cache_key,
                            schema_fingerprint=schema_fp,
                            tool_signatures=tool_signatures,
                            tenant_id=tenant_id,
                            caller_permissions=caller_permissions,
                            require_reliable=True,
                            principal_id=principal_id,
                            policy_engine=self.policy_engine,
                        )
                        if cached and explanation.is_reused:
                            self._step_stats[fn_name]["cache_hits"] += 1
                            self.metrics.record_cache_hit(fn_name)
                            self.metrics.record_step(fn_name, time.perf_counter() - t0, "cache_hit")
                            span.record_procedural_decision(
                                reused=True,
                                procedure_id=cached.intent_hash,
                                tenant_id=tenant_id,
                                side_effect=side_effect,
                                status=explanation.status.value,
                            )
                            return cached.procedure

                    # 3. Cold execution with active trace capture
                    captured_steps: list[TraceStep] = []
                    token = _ACTIVE_TRACE_STEPS.set(captured_steps)
                    try:
                        result = fn(*args, **kwargs)
                    finally:
                        _ACTIVE_TRACE_STEPS.reset(token)

                    # 4. C2C schema validation
                    if validates and isinstance(result, dict):
                        self._step_stats[fn_name]["validations"] += 1
                        validation = self.validator.validate(result, validates)

                        if not validation.valid:
                            self._step_stats[fn_name]["failures"] += 1

                            if on_validation_error:
                                return on_validation_error(result, validation)

                            for _attempt in range(max_retries):
                                result = fn(*args, **kwargs)
                                if isinstance(result, dict):
                                    validation = self.validator.validate(result, validates)
                                    if validation.valid:
                                        result = validation.data
                                        break
                            else:
                                raise ValueError(
                                    f"Validation failed after {max_retries} retries:\n"
                                    + "\n".join(validation.errors)
                                )
                        else:
                            result = validation.data

                    # 5. Compile IR & procedural cache
                    if cache:
                        self._compile_trace_if_present(
                            fn_name, captured_steps, bound_inputs, result, validates,
                            tenant_id, caller_permissions, shadow_mode, tool_dispatcher,
                        )
                        self.procedural.compile(
                            intent=cache_key,
                            trajectory=result,
                            parameters=bound_inputs,
                            schema_fingerprint=schema_fp,
                            tool_signatures=tool_signatures,
                            env_keys=env_keys,
                            tenant_id=tenant_id,
                            required_permissions=caller_permissions or [],
                            side_effect_class=side_effect,
                            min_confidence=0.8,
                            min_success_count=1 if validates else 3,
                        )
                        self.procedural.record_success(cache_key)

                    span.set_attribute(GenAIAttributes.DECISION_REUSED, False)
                    self.metrics.record_step(fn_name, time.perf_counter() - t0, "success")
                    self.metrics.set_cache_size(self.procedural.size)
                    return result

            return wrapper
        return decorator

    @property
    def stats(self) -> dict[str, Any]:
        """Get aggregate statistics."""
        return {
            "steps": dict(self._step_stats),
            "validator": self.validator.stats,
            "procedural_cache_size": self.procedural.size,
            "compiled_irs": len(self._compiled_irs),
        }


# Convenience: module-level decorator
_default_layer = SemanticLayer()


def step(
    validates: type[BaseModel] | None = None,
    cache: bool = False,
    max_retries: int = 3,
    **kwargs: Any,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Module-level convenience decorator using the default SemanticLayer."""
    return _default_layer.step(validates=validates, cache=cache, max_retries=max_retries, **kwargs)
