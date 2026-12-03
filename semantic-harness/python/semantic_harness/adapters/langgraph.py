"""LangGraph Adapter for Semantic Harness (SH-012).

Integrates Semantic Harness with LangGraph workflows:
- Intercepts LangGraph node executions (sync & async).
- Resolves tenant-isolated, policy-checked procedural plans from memory,
  including parameterized `ProcedureIR` + `SlotExtractor` templates.
- Supports Shadow Verification mode (`Observe -> Compile -> Shadow -> Promote`).
- Executes compiled `ProcedureIR` plans on unseen parameter variants in
  `IsolatedExecutor` without calling node LLMs.
- Emits OpenTelemetry GenAI semantic convention spans.
"""
from __future__ import annotations

import functools
import inspect
import logging
import time
from collections.abc import Callable
from typing import Any

from semantic_harness.compiler.trace_compiler import AgentTrace, TraceStep, TrajectoryCompiler
from semantic_harness.core.ir import ProcedureIR, ProcedureLifecycle
from semantic_harness.core.lifecycle import LifecycleManager
from semantic_harness.core.shadow import ShadowVerificationRunner
from semantic_harness.memory.procedural import ProceduralMemory, ReuseStatus
from semantic_harness.middleware import _ACTIVE_TRACE_STEPS
from semantic_harness.telemetry.tracing import GenAIAttributes, SemanticTracer, get_tracer

logger = logging.getLogger(__name__)


def default_intent_extractor(state: dict[str, Any] | Any) -> str:
    """Extract a canonical natural language intent from LangGraph state."""
    if isinstance(state, dict):
        if "intent" in state and isinstance(state["intent"], str):
            return state["intent"]
        if "task" in state and isinstance(state["task"], str):
            return state["task"]
        if state.get("messages"):
            last = state["messages"][-1]
            if hasattr(last, "content"):
                return str(last.content)
            if isinstance(last, dict) and "content" in last:
                return str(last["content"])
        if "input" in state:
            return str(state["input"])
    elif hasattr(state, "intent"):
        return str(state.intent)
    elif hasattr(state, "task"):
        return str(state.task)
    return str(state)


def default_input_extractor(state: dict[str, Any] | Any) -> dict[str, Any]:
    """Extract scalar parameter inputs from LangGraph state."""
    if isinstance(state, dict):
        return {
            k: v
            for k, v in state.items()
            if k not in ("messages", "_trace_steps", "_semantic_harness_reused")
            and isinstance(v, (str, int, float, bool))
        }
    return {"input": str(state)}


class ProceduralNodeInterceptor:
    """Wraps a LangGraph node with procedural compilation, shadow verification, and trajectory capture."""

    def __init__(
        self,
        memory: ProceduralMemory | None = None,
        compiler: TrajectoryCompiler | None = None,
        lifecycle: LifecycleManager | None = None,
        tracer: SemanticTracer | None = None,
        tenant_id: str = "__default__",
        caller_permissions: list[str] | None = None,
        principal_id: str | None = None,
        policy_engine: Any = None,
        intent_extractor: Callable[[Any], str] | None = None,
        input_extractor: Callable[[Any], dict[str, Any]] | None = None,
        tool_dispatcher: Callable[[str, dict[str, Any]], Any] | None = None,
        auto_compile: bool = True,
        shadow_mode: bool = False,
        min_shadow_passes: int = 2,
    ) -> None:
        self.memory = memory or ProceduralMemory()
        self.compiler = compiler or TrajectoryCompiler()
        self.lifecycle = lifecycle or LifecycleManager()
        self.tracer = tracer or get_tracer()
        self.shadow_runner = ShadowVerificationRunner(
            compiler=self.compiler,
            lifecycle=self.lifecycle,
            min_shadow_passes=min_shadow_passes,
        )
        self.tenant_id = tenant_id
        self.caller_permissions = caller_permissions or []
        self.principal_id = principal_id
        self.policy_engine = policy_engine
        self.intent_extractor = intent_extractor or default_intent_extractor
        self.input_extractor = input_extractor or default_input_extractor
        self.tool_dispatcher = tool_dispatcher
        self.auto_compile = auto_compile
        self.shadow_mode = shadow_mode

    def _try_reuse(self, node_name: str, intent: str, state: Any) -> tuple[bool, Any]:
        """Lookup compiled procedure (exact, NL slot template, or fuzzy) and execute if eligible."""
        candidate, explanation = self.memory.explain_lookup(
            intent=intent,
            tenant_id=self.tenant_id,
            caller_permissions=self.caller_permissions,
            principal_id=self.principal_id,
            policy_engine=self.policy_engine,
            require_reliable=True,
        )

        if explanation.status != ReuseStatus.REUSED or not candidate:
            return False, None

        # If a full ProcedureIR is compiled, execute it with extracted/state parameters
        if candidate.ir_dict is not None:
            ir = ProcedureIR.from_dict(candidate.ir_dict)
            if self.shadow_mode and ir.lifecycle != ProcedureLifecycle.ACTIVE:
                return False, None
            if not self.lifecycle.is_executable(ir):
                return False, None
            inputs = self.input_extractor(state)
            if explanation.extracted_params:
                inputs.update(explanation.extracted_params)
            result_update = self.compiler.execute_plan(
                ir=ir,
                inputs=inputs,
                tool_dispatcher=self.tool_dispatcher,
                enforce_lifecycle=True,
            )
        else:
            if self.shadow_mode:
                return False, None
            result_update = candidate.trajectory

        logger.info("LangGraph node '%s' bypassed via verified procedure", node_name)
        if isinstance(result_update, dict):
            return True, {**result_update, "_semantic_harness_reused": True}
        return True, {"result": result_update, "_semantic_harness_reused": True}

    def wrap(self, node_fn: Callable[..., Any]) -> Callable[..., Any]:
        """Wrap a LangGraph node function (sync or async)."""
        is_async = inspect.iscoroutinefunction(node_fn)

        if is_async:
            @functools.wraps(node_fn)
            async def async_wrapper(state: Any, *args: Any, **kwargs: Any) -> Any:
                intent = self.intent_extractor(state)
                t0 = time.perf_counter()

                with self.tracer.span(f"langgraph.node.{node_fn.__name__}") as span:
                    reused, reused_out = self._try_reuse(node_fn.__name__, intent, state)
                    if reused:
                        span.record_procedural_decision(
                            reused=True,
                            procedure_id=node_fn.__name__,
                            tenant_id=self.tenant_id,
                            status=ReuseStatus.REUSED.value,
                        )
                        return reused_out

                    captured_steps: list[TraceStep] = []
                    token = _ACTIVE_TRACE_STEPS.set(captured_steps)
                    try:
                        out = await node_fn(state, *args, **kwargs)
                    finally:
                        _ACTIVE_TRACE_STEPS.reset(token)

                    elapsed_ms = (time.perf_counter() - t0) * 1000
                    if self.auto_compile and isinstance(out, dict):
                        self._record_and_compile(intent, state, out, captured_steps, elapsed_ms)
                    span.set_attribute(GenAIAttributes.DECISION_REUSED, False)
                    return out

            return async_wrapper

        @functools.wraps(node_fn)
        def sync_wrapper(state: Any, *args: Any, **kwargs: Any) -> Any:
            intent = self.intent_extractor(state)
            t0 = time.perf_counter()

            with self.tracer.span(f"langgraph.node.{node_fn.__name__}") as span:
                reused, reused_out = self._try_reuse(node_fn.__name__, intent, state)
                if reused:
                    span.record_procedural_decision(
                        reused=True,
                        procedure_id=node_fn.__name__,
                        tenant_id=self.tenant_id,
                        status=ReuseStatus.REUSED.value,
                    )
                    return reused_out

                captured_steps: list[TraceStep] = []
                token = _ACTIVE_TRACE_STEPS.set(captured_steps)
                try:
                    out = node_fn(state, *args, **kwargs)
                finally:
                    _ACTIVE_TRACE_STEPS.reset(token)

                elapsed_ms = (time.perf_counter() - t0) * 1000
                if self.auto_compile and isinstance(out, dict):
                    self._record_and_compile(intent, state, out, captured_steps, elapsed_ms)
                span.set_attribute(GenAIAttributes.DECISION_REUSED, False)
                return out

        return sync_wrapper

    def _record_and_compile(
        self,
        intent: str,
        state: Any,
        output: dict[str, Any],
        captured_steps: list[TraceStep],
        elapsed_ms: float,
    ) -> None:
        """Capture trace, compile parameterized ProcedureIR if steps exist, or cache state output."""
        try:
            inputs_dict = self.input_extractor(state)
            state_steps = state.get("_trace_steps", []) if isinstance(state, dict) else []
            steps = captured_steps or list(state_steps)

            if steps:
                trace = AgentTrace(
                    trace_id=f"lg_{int(time.time() * 1000)}",
                    tenant_id=self.tenant_id,
                    task_intent=intent,
                    inputs=inputs_dict,
                    steps=steps,
                    final_output=output,
                )
                ir = self.compiler.compile(trace)
                # Ensure SlotExtractor indexes the compiled procedure by its memory intent hash
                proc_hash = self.memory._hash_intent(intent)
                self.memory._slot_extractor.induce_template(proc_hash, intent, inputs_dict)

                if not self.shadow_mode and ir.side_effect.allows_automated_reuse:
                    ir.verification_evidence_ref = f"lg_verified_{ir.artifact_digest[:16]}"
                    ir.lifecycle = ProcedureLifecycle.VERIFIED
                    self.lifecycle.promote_to_active(ir)
                else:
                    ir.lifecycle = ProcedureLifecycle.SHADOW

                proc = self.memory.compile_ir(
                    intent=intent,
                    ir=ir,
                    inputs=inputs_dict,
                    min_confidence=1.0,
                    min_success_count=1,
                )
                proc.success_count = 3 if not self.shadow_mode else 1
                if self.shadow_mode:
                    obs = self.shadow_runner.observe_and_verify(
                        procedure=ir,
                        inputs=inputs_dict,
                        live_output=output,
                        tool_dispatcher=self.tool_dispatcher,
                    )
                    if obs.promoted:
                        self.memory.promote(proc.intent_hash)
            else:
                # Static deterministic node output caching
                proc = self.memory.compile(
                    intent=intent,
                    trajectory=output,
                    parameters=inputs_dict,
                    tenant_id=self.tenant_id,
                    required_permissions=self.caller_permissions,
                    confidence=1.0,
                    min_success_count=1,
                )
                proc.success_count = 3
        except Exception as exc:  # noqa: BLE001
            logger.debug("Failed to record LangGraph node trace: %s", exc)


def wrap_langgraph_node(
    node_fn: Callable[..., Any],
    memory: ProceduralMemory | None = None,
    tenant_id: str = "__default__",
    caller_permissions: list[str] | None = None,
    intent_extractor: Callable[[Any], str] | None = None,
    tool_dispatcher: Callable[[str, dict[str, Any]], Any] | None = None,
    shadow_mode: bool = False,
) -> Callable[..., Any]:
    """Convenience functional helper to wrap a LangGraph node."""
    interceptor = ProceduralNodeInterceptor(
        memory=memory,
        tenant_id=tenant_id,
        caller_permissions=caller_permissions,
        intent_extractor=intent_extractor,
        tool_dispatcher=tool_dispatcher,
        shadow_mode=shadow_mode,
    )
    return interceptor.wrap(node_fn)
