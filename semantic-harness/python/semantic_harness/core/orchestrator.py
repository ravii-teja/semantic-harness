"""Multi-Agent Orchestrator and Team Coordinator for Semantic Harness.

Coordinates specialized autonomous agents (e.g. Research, Database Query, Code Review, Auditor)
sharing a unified distributed Procedural Memory cache, Knowledge Graph, tenant isolation,
and OpenTelemetry GenAI event lifecycle.
"""
from __future__ import annotations

from typing import Any

from semantic_harness.core.agent import Agent
from semantic_harness.memory.graph import GraphMemory
from semantic_harness.memory.procedural import ProceduralMemory
from semantic_harness.telemetry.tracing import GenAIAttributes, SemanticTracer, get_tracer


class AgentOrchestrator:
    """Enterprise multi-agent team coordinator sharing cognitive procedural memory."""

    def __init__(
        self,
        shared_memory: ProceduralMemory | None = None,
        shared_graph: GraphMemory | None = None,
        tenant_id: str = "__default__",
        tracer: SemanticTracer | None = None,
    ) -> None:
        self.shared_memory = shared_memory or ProceduralMemory()
        self.shared_graph = shared_graph or GraphMemory()
        self.tenant_id = tenant_id
        self.tracer = tracer or get_tracer()
        self.agents: dict[str, Agent] = {}

    def register_agent(self, role: str, agent: Agent) -> None:
        """Register a specialist agent role in the orchestrator."""
        self.agents[role] = agent
        agent.procedural = self.shared_memory

    async def delegate(
        self,
        role: str,
        task: str,
        tenant_id: str | None = None,
        caller_permissions: list[str] | None = None,
    ) -> Any:
        """Route task to a specialist agent, caching verified outputs in shared procedural memory."""
        if role not in self.agents:
            raise ValueError(f"Agent role '{role}' not registered. Available: {list(self.agents.keys())}")

        active_tenant = tenant_id or self.tenant_id
        intent = f"{role}:{task}"

        with self.tracer.span(f"orchestrator.delegate.{role}") as span:
            cached, explanation = self.shared_memory.explain_lookup(
                intent=intent,
                tenant_id=active_tenant,
                caller_permissions=caller_permissions,
                require_reliable=True,
                fail_closed=False if active_tenant == "__default__" else True,
            )
            if cached and explanation.is_reused:
                span.record_procedural_decision(
                    reused=True,
                    procedure_id=cached.intent_hash,
                    tenant_id=active_tenant,
                    status=explanation.status.value,
                )
                return self.shared_memory.execute_reused(
                    cached,
                    inputs=explanation.extracted_params or None,
                )

            span.set_attribute(GenAIAttributes.DECISION_REUSED, False)
            agent = self.agents[role]
            result = await agent.arun(task)

            self.shared_memory.compile(
                intent=intent,
                trajectory=result,
                tenant_id=active_tenant,
                required_permissions=caller_permissions or [],
                confidence=1.0,
                min_success_count=1,
            )
            self.shared_memory.record_success(intent)
            return result

    async def broadcast_pipeline(
        self,
        pipeline_steps: list[tuple[str, str]],
        tenant_id: str | None = None,
        caller_permissions: list[str] | None = None,
    ) -> list[Any]:
        """Execute sequential pipeline of (role, task) delegating across specialist agents."""
        results: list[Any] = []
        for role, task in pipeline_steps:
            res = await self.delegate(
                role,
                task,
                tenant_id=tenant_id,
                caller_permissions=caller_permissions,
            )
            results.append(res)
        return results
