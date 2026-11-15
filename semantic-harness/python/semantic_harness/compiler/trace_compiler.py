"""Trajectory Compiler v1: Compiles Agent Execution Traces into Generalized Typed Procedure IR.

Addresses SH-007:
Unlike naive response caching which merely records `task_string -> final_response`,
the Trajectory Compiler:
1. Analyzes successful agent execution traces (inputs, tool calls, computations).
2. Performs parameter induction: recognizes input literals in step arguments and binds
   them as typed variables ($param_name).
3. Produces a canonical ProcedureIR with typed inputs, steps, and side-effect annotations.
4. Executes the compiled plan on unseen parameter inputs through deterministic step
   evaluation and sandboxed IsolatedExecutor, achieving 100% token avoidance.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from semantic_harness.core.ir import (
    ExecutionPolicy,
    PostconditionContract,
    PreconditionContract,
    ProcedureIR,
    ProcedureLifecycle,
    ProcedureStep,
    RiskTier,
    SideEffectClass,
)
from semantic_harness.execution.isolated import IsolatedExecutor

logger = logging.getLogger(__name__)


@dataclass
class TraceStep:
    """A recorded action step from an agent execution trace."""
    id: str
    action_type: str  # "tool_call" | "code_execution" | "transform"
    tool_name: str | None = None
    tool_args: dict[str, Any] = field(default_factory=dict)
    code: str | None = None
    output: Any = None
    side_effect: SideEffectClass = SideEffectClass.PURE


@dataclass
class AgentTrace:
    """A full recorded agent trajectory from task initiation to final answer."""
    trace_id: str
    task_intent: str
    inputs: dict[str, Any]
    steps: list[TraceStep]
    final_output: Any
    tenant_id: str = "__default__"


class TrajectoryCompiler:
    """Compiles recorded agent traces into generalized, executable ProcedureIR."""

    def __init__(self, isolated_executor: IsolatedExecutor | None = None) -> None:
        self.executor = isolated_executor or IsolatedExecutor(default_timeout=5.0)

    def _induce_parameters(
        self,
        raw_val: Any,
        inputs: dict[str, Any],
    ) -> tuple[Any, set[str]]:
        """Scan data structures for literal occurrences of task inputs and bind them as variables."""
        used_params: set[str] = set()

        if isinstance(raw_val, str):
            res_str = raw_val
            for param_name, param_val in inputs.items():
                if isinstance(param_val, str) and param_val in res_str:
                    res_str = res_str.replace(param_val, f"${{{param_name}}}")
                    used_params.add(param_name)
                elif isinstance(param_val, (int, float)) and str(param_val) == res_str:
                    res_str = f"${{{param_name}}}"
                    used_params.add(param_name)
            return res_str, used_params

        if isinstance(raw_val, dict):
            res_dict = {}
            for k, v in raw_val.items():
                templated_v, sub_params = self._induce_parameters(v, inputs)
                res_dict[k] = templated_v
                used_params.update(sub_params)
            return res_dict, used_params

        if isinstance(raw_val, list):
            res_list = []
            for item in raw_val:
                templated_item, sub_params = self._induce_parameters(item, inputs)
                res_list.append(templated_item)
                used_params.update(sub_params)
            return res_list, used_params

        return raw_val, used_params

    def compile(
        self,
        trace: AgentTrace,
        procedure_id: str | None = None,
        version: str = "1.0.0",
        risk_tier: RiskTier = RiskTier.LOW,
    ) -> ProcedureIR:
        """Compile an AgentTrace into a generalized, typed ProcedureIR."""
        proc_id = procedure_id or f"proc_{trace.task_intent.strip().lower().replace(' ', '_')}"
        all_params: set[str] = set(trace.inputs.keys())
        ir_steps: list[ProcedureStep] = []

        for idx, step in enumerate(trace.steps):
            output_var = f"step_{idx}_out"

            if step.action_type == "tool_call":
                templated_args, _ = self._induce_parameters(step.tool_args, trace.inputs)
                ir_steps.append(
                    ProcedureStep(
                        id=step.id or f"step_{idx}",
                        tool_ref=step.tool_name,
                        args_template=templated_args if isinstance(templated_args, dict) else {"arg": templated_args},
                        side_effect=step.side_effect,
                        output_key=output_var,
                    )
                )

            elif step.action_type in ("code_execution", "transform") and step.code:
                # Replace literal input values in code strings
                code_templated = step.code
                for p_k, p_v in trace.inputs.items():
                    if isinstance(p_v, str):
                        code_templated = code_templated.replace(repr(p_v), f"params['{p_k}']")
                        code_templated = code_templated.replace(f'"{p_v}"', f"params['{p_k}']")
                        code_templated = code_templated.replace(f"'{p_v}'", f"params['{p_k}']")
                    elif isinstance(p_v, (int, float)):
                        code_templated = re.sub(
                            rf"\b{re.escape(str(p_v))}\b",
                            f"params['{p_k}']",
                            code_templated,
                        )

                ir_steps.append(
                    ProcedureStep(
                        id=step.id or f"step_{idx}",
                        executor_ref="python_isolated",
                        code=code_templated,
                        side_effect=step.side_effect,
                        output_key=output_var,
                    )
                )

        ir = ProcedureIR(
            api_version="semantic-harness/v1",
            procedure_id=proc_id,
            version=version,
            owner_tenant=trace.tenant_id,
            source_trace_ids=[trace.trace_id],
            parameters=sorted(all_params),
            steps=ir_steps,
            preconditions=PreconditionContract(
                required_permissions=[s.tool_ref for s in ir_steps if s.tool_ref],
            ),
            postconditions=PostconditionContract(),
            execution=ExecutionPolicy(
                risk_tier=risk_tier,
                timeout_ms=5000,
            ),
            lifecycle=ProcedureLifecycle.COMPILED,
        )
        ir.compute_digest()
        return ir

    def _resolve_template(self, template: Any, scope: dict[str, Any]) -> Any:
        """Resolve parameter placeholders (${var}) using current scope."""
        if isinstance(template, str):
            val = template
            # Exact match for single variable placeholder
            m = re.fullmatch(r"\$\{([a-zA-Z0-9_]+)\}", val)
            if m:
                var_name = m.group(1)
                return scope.get(var_name, val)

            # Substring template interpolation
            for k, v in scope.items():
                placeholder = f"${{{k}}}"
                if placeholder in val:
                    val = val.replace(placeholder, str(v))
            return val

        if isinstance(template, dict):
            return {k: self._resolve_template(v, scope) for k, v in template.items()}

        if isinstance(template, list):
            return [self._resolve_template(item, scope) for item in template]

        return template

    def execute_plan(
        self,
        ir: ProcedureIR,
        inputs: dict[str, Any],
        tool_dispatcher: Callable[[str, dict[str, Any]], Any] | None = None,
    ) -> Any:
        """Execute a compiled ProcedureIR on unseen parameter inputs without an LLM."""
        scope: dict[str, Any] = dict(inputs)
        last_result: Any = None

        for step in ir.steps:
            if step.tool_ref:
                if not tool_dispatcher:
                    raise RuntimeError(f"Tool dispatcher required to execute step with tool_ref '{step.tool_ref}'")
                resolved_args = self._resolve_template(step.args_template, scope)
                tool_out = tool_dispatcher(step.tool_ref, resolved_args)
                if step.output_key:
                    scope[step.output_key] = tool_out
                last_result = tool_out

            elif step.code:
                # Prepare execution inputs from current scope
                exec_res = self.executor.execute(
                    code=step.code,
                    params=scope,
                    inputs=scope,
                )
                if not exec_res.success:
                    raise RuntimeError(f"Step '{step.id}' execution failed: {exec_res.error}")
                if step.output_key:
                    scope[step.output_key] = exec_res.return_value
                last_result = exec_res.return_value

        return last_result
