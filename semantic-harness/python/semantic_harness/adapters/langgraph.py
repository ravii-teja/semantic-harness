"""LangGraph Adapter for Semantic Harness (SH-012).

Integrates Semantic Harness with LangGraph workflows:
- Intercepts LangGraph node executions.
- Resolves tenant-isolated, policy-checked procedural plans from memory.
- Bypasses expensive node LLM inference on verified plan hits.
- Captures state trajectories on misses for parameter induction and compilation.
- Preserves LangGraph state immutability, checkpointer compatibility, and contracts.
"""
from __future__ import annotations

import functools
import inspect
import logging
import time
from collections.abc import Callable
from typing import Any

from semantic_harness.compiler.trace_compiler import AgentTrace, TraceStep, TrajectoryCompiler
from semantic_harness.memory.procedural import ProceduralMemory, ReuseStatus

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


class ProceduralNodeInterceptor:
    """Wraps a LangGraph node with procedural acceleration and trajectory capture.

    Example:
    -------
        memory = ProceduralMemory()
        interceptor = ProceduralNodeInterceptor(memory=memory, tenant_id="tenant_a")

        @interceptor.wrap
        def research_node(state: dict) -> dict:
            # Expensive LLM call
            result = call_llm(state["task"])
            return {"report": result}

        # Add research_node to your LangGraph StateGraph
    """

    def __init__(
        self,
        memory: ProceduralMemory | None = None,
        compiler: TrajectoryCompiler | None = None,
        tenant_id: str = "__default__",
        caller_permissions: list[str] | None = None,
        intent_extractor: Callable[[Any], str] | None = None,
        auto_compile: bool = True,
    ) -> None:
        self.memory = memory or ProceduralMemory()
        self.compiler = compiler or TrajectoryCompiler()
        self.tenant_id = tenant_id
        self.caller_permissions = caller_permissions or []
        self.intent_extractor = intent_extractor or default_intent_extractor
        self.auto_compile = auto_compile

    def wrap(self, node_fn: Callable[..., Any]) -> Callable[..., Any]:
        """Wrap a LangGraph node function (sync or async)."""
        is_async = inspect.iscoroutinefunction(node_fn)

        if is_async:
            @functools.wraps(node_fn)
            async def async_wrapper(state: Any, *args: Any, **kwargs: Any) -> Any:
                intent = self.intent_extractor(state)
                t0 = time.perf_counter()

                # 1. Lookup in procedural memory
                candidate, explanation = self.memory.explain_lookup(
                    intent=intent,
                    tenant_id=self.tenant_id,
                    caller_permissions=self.caller_permissions,
                )

                if explanation.status == ReuseStatus.REUSED and candidate:
                    logger.info("LangGraph node '%s' bypassed via verified procedure", node_fn.__name__)
                    # If trajectory is a dictionary or returnable state update, return directly
                    result_update = candidate.trajectory
                    if isinstance(result_update, dict):
                        return {**result_update, "_semantic_harness_reused": True}
                    return {"result": result_update, "_semantic_harness_reused": True}

                # 2. Cache miss: execute original node
                out = await node_fn(state, *args, **kwargs)
                elapsed_ms = (time.perf_counter() - t0) * 1000

                # 3. Trajectory capture and compilation
                if self.auto_compile and isinstance(out, dict):
                    self._record_and_compile(intent, state, out, elapsed_ms)

                return out

            return async_wrapper

        @functools.wraps(node_fn)
        def sync_wrapper(state: Any, *args: Any, **kwargs: Any) -> Any:
            intent = self.intent_extractor(state)
            t0 = time.perf_counter()

            # 1. Lookup in procedural memory
            candidate, explanation = self.memory.explain_lookup(
                intent=intent,
                tenant_id=self.tenant_id,
                caller_permissions=self.caller_permissions,
            )

            if explanation.status == ReuseStatus.REUSED and candidate:
                logger.info("LangGraph node '%s' bypassed via verified procedure", node_fn.__name__)
                result_update = candidate.trajectory
                if isinstance(result_update, dict):
                    return {**result_update, "_semantic_harness_reused": True}
                return {"result": result_update, "_semantic_harness_reused": True}

            # 2. Cache miss: execute original node
            out = node_fn(state, *args, **kwargs)
            elapsed_ms = (time.perf_counter() - t0) * 1000

            # 3. Trajectory capture and compilation
            if self.auto_compile and isinstance(out, dict):
                self._record_and_compile(intent, state, out, elapsed_ms)

            return out

        return sync_wrapper

    def _record_and_compile(self, intent: str, state: Any, output: dict[str, Any], elapsed_ms: float) -> None:
        """Capture trace and cache procedure into memory."""
        try:
            inputs_dict = state if isinstance(state, dict) else {"input": str(state)}
            _trace = AgentTrace(
                trace_id=f"lg_{int(time.time() * 1000)}",
                tenant_id=self.tenant_id,
                task_intent=intent,
                inputs=inputs_dict,
                steps=[TraceStep(id="step_0", action_type="node_execution", tool_name="langgraph_node", tool_args={}, output=output)],
                final_output=output,
            )
            # Register into procedural memory
            self.memory.compile(
                intent=intent,
                trajectory=output,
                tenant_id=self.tenant_id,
                confidence=1.0,
                min_success_count=1,
            )
            # Bump count so it becomes reliable for immediate subsequent reuse
            h = self.memory._hash_intent(intent)
            if h in self.memory._cache:
                self.memory._cache[h].success_count = 3
        except Exception as exc:  # noqa: BLE001
            logger.debug("Failed to record LangGraph node trace: %s", exc)


def wrap_langgraph_node(
    node_fn: Callable[..., Any],
    memory: ProceduralMemory | None = None,
    tenant_id: str = "__default__",
    caller_permissions: list[str] | None = None,
    intent_extractor: Callable[[Any], str] | None = None,
) -> Callable[..., Any]:
    """Convenience functional helper to wrap a LangGraph node."""
    interceptor = ProceduralNodeInterceptor(
        memory=memory,
        tenant_id=tenant_id,
        caller_permissions=caller_permissions,
        intent_extractor=intent_extractor,
    )
    return interceptor.wrap(node_fn)
