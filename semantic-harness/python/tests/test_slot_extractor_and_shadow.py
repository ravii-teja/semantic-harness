"""Tests for SlotExtractor, ShadowVerificationRunner, @step IR compilation, LangGraph IR, and save/load parity."""
from __future__ import annotations

import os
import tempfile

from pydantic import BaseModel

from semantic_harness.adapters.langgraph import ProceduralNodeInterceptor
from semantic_harness.compiler.slot_extractor import SlotExtractor
from semantic_harness.compiler.trace_compiler import AgentTrace, TraceStep, TrajectoryCompiler
from semantic_harness.core.ir import ProcedureLifecycle, SideEffectClass
from semantic_harness.core.shadow import ShadowVerificationRunner
from semantic_harness.memory.procedural import ProceduralMemory
from semantic_harness.middleware import SemanticLayer, record_trace_step


class SalesResult(BaseModel):
    region: str
    revenue: int


def test_slot_extractor_induces_and_extracts_typed_slots() -> None:
    extractor = SlotExtractor()
    tpl = extractor.induce_template(
        procedure_id="proc_sales",
        intent_text="Calculate revenue for North America in year 2025 with tax 0.08",
        inputs={"region": "North America", "year": 2025, "tax": 0.08},
    )
    assert "${region}" in tpl.template_text
    assert "${year}" in tpl.template_text
    assert "${tax}" in tpl.template_text

    matched = extractor.match("Calculate revenue for Europe in year 2026 with tax 0.19")
    assert matched is not None
    _, params = matched
    assert params["region"] == "Europe"
    assert params["year"] == 2026
    assert abs(params["tax"] - 0.19) < 1e-9


def test_procedural_memory_compile_ir_and_unseen_nl_execution() -> None:
    mem = ProceduralMemory()
    compiler = TrajectoryCompiler()

    trace = AgentTrace(
        trace_id="t1",
        task_intent="Compute regional sales for North America",
        inputs={"region": "North America"},
        steps=[
            TraceStep(
                id="s0",
                action_type="code_execution",
                code="rates = {'North America': 500, 'Europe': 300, 'APAC': 850}; result = {'region': params['region'], 'revenue': rates[params['region']]}",
                output={"region": "North America", "revenue": 500},
                side_effect=SideEffectClass.PURE,
            )
        ],
        final_output={"region": "North America", "revenue": 500},
    )
    ir = compiler.compile(trace, procedure_id="proc_regional_sales")
    ir.verification_evidence_ref = "evi_test"
    ir.lifecycle = ProcedureLifecycle.ACTIVE

    proc = mem.compile_ir(
        intent="Compute regional sales for North America",
        ir=ir,
        inputs={"region": "North America"},
        min_success_count=1,
    )
    mem.record_success(proc.intent_text)

    # Unseen NL query ("APAC") matches template & executes ProcedureIR without LLM!
    hit, exp = mem.explain_lookup("Compute regional sales for APAC", require_reliable=True)
    assert hit is not None
    assert exp.is_reused is True
    assert exp.extracted_params == {"region": "APAC"}

    out = mem.execute_reused(hit, inputs=exp.extracted_params, compiler=compiler)
    assert out == {"region": "APAC", "revenue": 850}


def test_procedural_memory_save_load_preserves_security_and_ir() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, "proc_v4.json")
        mem = ProceduralMemory()
        compiler = TrajectoryCompiler()
        trace = AgentTrace(
            trace_id="t2",
            task_intent="Multiply by 5",
            inputs={"x": 5},
            steps=[TraceStep(id="s0", action_type="code_execution", code="result = params['x'] * 2", output=10)],
            final_output=10,
        )
        ir = compiler.compile(trace)
        ir.owner_tenant = "tenant_x"
        mem.compile_ir(intent="Multiply by 5", ir=ir, inputs={"x": 5}, min_success_count=1)
        mem.record_success("Multiply by 5")
        mem.revoke("Multiply by 5", reason="audit check")
        mem.save(path)

        mem2 = ProceduralMemory()
        loaded = mem2.load(path)
        assert loaded == 1
        proc = mem2.get_all()[0]
        assert proc.tenant_id == "tenant_x"
        assert proc.revoked is True
        assert proc.revocation_reason == "audit check"
        assert proc.ir_dict is not None
        assert proc.template_text is not None


def test_step_decorator_parameterized_ir_reuse_on_unseen_args() -> None:
    layer = SemanticLayer()
    llm_calls = 0

    @layer.step(validates=SalesResult, cache=True)
    def get_sales(region: str) -> dict:
        nonlocal llm_calls
        llm_calls += 1
        db = {"North America": 500, "Europe": 300, "APAC": 850}
        record_trace_step(
            action_type="code_execution",
            code="db = {'North America': 500, 'Europe': 300, 'APAC': 850}; result = {'region': params['region'], 'revenue': db[params['region']]}",
            side_effect=SideEffectClass.PURE,
        )
        return {"region": region, "revenue": db[region]}

    # Turn 1 (Cold): executes function and compiles ProcedureIR
    r1 = get_sales("North America")
    assert r1 == SalesResult(region="North America", revenue=500)
    assert llm_calls == 1

    # Turn 2 (Unseen arg 'APAC'): executes compiled ProcedureIR in IsolatedExecutor, 0 function/LLM calls!
    r2 = get_sales("APAC")
    assert r2 == SalesResult(region="APAC", revenue=850)
    assert llm_calls == 1
    assert layer.stats["steps"]["get_sales"]["cache_hits"] == 1


def test_shadow_verification_promotes_and_suspends_on_drift() -> None:
    compiler = TrajectoryCompiler()
    runner = ShadowVerificationRunner(compiler=compiler, min_shadow_passes=2)
    trace = AgentTrace(
        trace_id="t_shadow",
        task_intent="double number 3",
        inputs={"n": 3},
        steps=[TraceStep(id="s0", action_type="code_execution", code="result = params['n'] * 2", output=6)],
        final_output=6,
    )
    ir = compiler.compile(trace, procedure_id="proc_double")

    obs1 = runner.observe_and_verify(ir, inputs={"n": 4}, live_output=8)
    assert obs1.matched is True
    assert obs1.promoted is False
    assert ir.lifecycle != ProcedureLifecycle.ACTIVE

    obs2 = runner.observe_and_verify(ir, inputs={"n": 5}, live_output=10)
    assert obs2.matched is True
    assert obs2.promoted is True
    assert ir.lifecycle == ProcedureLifecycle.ACTIVE

    # Divergence suspends active procedure immediately
    obs3 = runner.observe_and_verify(ir, inputs={"n": 5}, live_output=999)
    assert obs3.matched is False
    assert ir.lifecycle == ProcedureLifecycle.SUSPENDED


def test_langgraph_interceptor_parameterized_ir_on_unseen_inputs() -> None:
    memory = ProceduralMemory()
    interceptor = ProceduralNodeInterceptor(memory=memory, tenant_id="acme")
    calls = 0

    @interceptor.wrap
    def pricing_node(state: dict) -> dict:
        nonlocal calls
        calls += 1
        region = state["region"]
        record_trace_step(
            action_type="code_execution",
            code="prices = {'US': 100, 'EU': 120}; result = {'region': params['region'], 'price': prices[params['region']]}",
            side_effect=SideEffectClass.PURE,
        )
        return {"region": region, "price": 100 if region == "US" else 120}

    out1 = pricing_node({"task": "price for US", "region": "US"})
    assert calls == 1
    assert out1 == {"region": "US", "price": 100}

    # Unseen state parameter 'EU' hits compiled template & executes ProcedureIR!
    out2 = pricing_node({"task": "price for EU", "region": "EU"})
    assert calls == 1
    assert out2["region"] == "EU"
    assert out2["price"] == 120
    assert out2["_semantic_harness_reused"] is True


def test_codeact_respects_isolated_execution_config() -> None:
    from semantic_harness.core.agent import Agent, AgentConfig
    from semantic_harness.execution.codeact import CodeActStrategy

    agent_iso = Agent(AgentConfig(ltm_db_path=":memory:", isolated_execution=True))
    repl_iso = CodeActStrategy(agent_iso)._make_repl()
    assert repl_iso.isolated is True
    res = repl_iso.execute("x = 21; result = x * 2")
    assert res.success is True
    assert res.return_value == 42
    # Persistent JSON-safe variable stays available on next step
    res2 = repl_iso.execute("result = x + 8")
    assert res2.success is True
    assert res2.return_value == 29
