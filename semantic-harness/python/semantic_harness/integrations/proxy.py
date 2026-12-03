"""OpenAI-Compatible HTTP Proxy Gateway (`semantic-harness proxy`).

Any existing agent framework (OpenAI SDK, LangChain, CrewAI, PydanticAI, AutoGen,
Cursor) can adopt Semantic Harness with ZERO code changes simply by setting:
    OPENAI_BASE_URL=http://localhost:8787/v1

Features:
- Serves `POST /v1/chat/completions`, `GET /v1/models`, `GET /health`, `GET /metrics`
- Enforces tenant isolation (`X-Tenant-Id` or AuthResolver) and `PolicyEngine`
- Executes verified cached / `ProcedureIR` trajectories at 0 tokens (<1ms)
- Emits `X-Semantic-Harness-Cache: HIT|MISS`, `X-Semantic-Harness-Tokens-Bypassed`,
  `X-Semantic-Harness-Cost-Saved`, and OpenTelemetry GenAI spans.
"""
from __future__ import annotations

import json
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from semantic_harness.compiler.trace_compiler import TrajectoryCompiler
from semantic_harness.core.tokenomics import ModelPricing, TokenomicsTracker
from semantic_harness.memory.procedural import ProceduralMemory, ReuseStatus
from semantic_harness.telemetry.metrics import MetricsCollector, get_metrics_collector
from semantic_harness.telemetry.tracing import GenAIAttributes, SemanticTracer, get_tracer


def _extract_intent(body: dict[str, Any]) -> str:
    messages = body.get("messages", [])
    for msg in reversed(messages):
        if isinstance(msg, dict) and msg.get("role") == "user":
            content = msg.get("content", "")
            if isinstance(content, list):
                return " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict)).strip()
            return str(content).strip()
    return json.dumps(messages, sort_keys=True)


def create_proxy_app(
    upstream_url: str = "https://api.openai.com/v1",
    upstream_handler: Callable[[dict[str, Any], dict[str, str]], Awaitable[dict[str, Any]]] | None = None,
    memory: ProceduralMemory | None = None,
    tokenomics: TokenomicsTracker | None = None,
    metrics: MetricsCollector | None = None,
    tracer: SemanticTracer | None = None,
    policy_engine: Any = None,
    require_reliable: bool = False,
) -> Any:
    """Create a Starlette ASGI OpenAI-compatible proxy application."""
    import httpx
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import JSONResponse, Response
    from starlette.routing import Route

    proc_mem = memory or ProceduralMemory()
    compiler = TrajectoryCompiler()
    tok = tokenomics or TokenomicsTracker()
    met = metrics or get_metrics_collector()
    trc = tracer or get_tracer()
    clean_upstream = upstream_url.rstrip("/")

    async def health(request: Request) -> JSONResponse:
        return JSONResponse({
            "status": "ok",
            "service": "semantic-harness-proxy",
            "upstream": clean_upstream,
            "cached_procedures": proc_mem.size,
        })

    async def prometheus_metrics(request: Request) -> Response:
        return Response(
            content=met.generate_prometheus_text(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    async def list_models(request: Request) -> JSONResponse:
        return JSONResponse({
            "object": "list",
            "data": [
                {"id": "gpt-4o", "object": "model", "owned_by": "semantic-harness-proxy"},
                {"id": "gpt-4o-mini", "object": "model", "owned_by": "semantic-harness-proxy"},
            ],
        })

    async def chat_completions(request: Request) -> JSONResponse:
        t0 = time.perf_counter()
        try:
            body = await request.json()
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"error": f"Invalid JSON body: {exc}"}, status_code=400)

        model = str(body.get("model", "gpt-4o"))
        tenant_id = request.headers.get("X-Tenant-Id", "__default__")
        intent = _extract_intent(body)
        cache_key = f"proxy:{model}:{intent}"

        with trc.span("proxy.chat.completions") as span:
            # 1. Procedural Cache Check (Skip if streaming)
            if not body.get("stream", False):
                cached, exp = proc_mem.explain_lookup(
                    intent=cache_key,
                    tenant_id=tenant_id,
                    require_reliable=require_reliable,
                    fail_closed=False if tenant_id == "__default__" else True,
                    policy_engine=policy_engine,
                )
                if exp.status == ReuseStatus.PERMISSION_DENIED:
                    return JSONResponse(
                        {"error": {"message": exp.rejection_reason, "type": "policy_denied"}},
                        status_code=403,
                    )
                if cached and exp.is_reused:
                    result_val = proc_mem.execute_reused(
                        cached,
                        inputs=exp.extracted_params or None,
                        compiler=compiler,
                    )
                    content_str = (
                        json.dumps(result_val)
                        if isinstance(result_val, (dict, list))
                        else str(result_val)
                    )
                    prompt_tok = max(1, len(intent) // 4)
                    comp_tok = max(1, len(content_str) // 4)
                    pricing = tok.pricing.get(model, ModelPricing(2.5, 10.0))
                    cost_saved = pricing.compute_cost(prompt_tok, comp_tok)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0

                    tok.record_turn(
                        turn_id=cached.intent_hash,
                        model_name=model,
                        prompt_tokens=prompt_tok,
                        completion_tokens=comp_tok,
                        cached_tokens=prompt_tok + comp_tok,
                        is_cache_hit=True,
                        latency_ms=elapsed_ms,
                    )
                    met.record_cache_hit("proxy.chat.completions")
                    span.record_procedural_decision(
                        reused=True,
                        procedure_id=cached.intent_hash,
                        tenant_id=tenant_id,
                        status="reused",
                        tokens_bypassed=prompt_tok + comp_tok,
                        cost_avoided_usd=cost_saved,
                    )

                    resp_payload = {
                        "id": f"chatcmpl-sh-{uuid.uuid4().hex[:12]}",
                        "object": "chat.completion",
                        "created": int(time.time()),
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "finish_reason": "stop",
                                "message": {"role": "assistant", "content": content_str},
                            }
                        ],
                        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    }
                    return JSONResponse(
                        resp_payload,
                        headers={
                            "X-Semantic-Harness-Cache": "HIT",
                            "X-Semantic-Harness-Tokens-Bypassed": str(prompt_tok + comp_tok),
                            "X-Semantic-Harness-Cost-Saved": f"${cost_saved:.6f}",
                            "X-Semantic-Harness-Latency-Ms": f"{elapsed_ms:.3f}",
                        },
                    )

            # 2. Forward to upstream OpenAI-compatible server
            fwd_headers = {
                k: v
                for k, v in request.headers.items()
                if k.lower() in ("authorization", "content-type", "openai-organization")
            }
            if upstream_handler is not None:
                upstream_data = await upstream_handler(body, fwd_headers)
            else:
                async with httpx.AsyncClient(timeout=60.0) as client:
                    up_resp = await client.post(
                        f"{clean_upstream}/chat/completions",
                        json=body,
                        headers=fwd_headers,
                    )
                    if up_resp.status_code >= 400:
                        return JSONResponse(up_resp.json(), status_code=up_resp.status_code)
                    upstream_data = up_resp.json()

            # 3. Compile valid non-tool response
            choices = upstream_data.get("choices", [])
            if choices and isinstance(choices[0], dict):
                msg = choices[0].get("message", {})
                content = msg.get("content")
                if content and not msg.get("tool_calls"):
                    proc_mem.compile(
                        intent=cache_key,
                        trajectory=content,
                        tenant_id=tenant_id,
                        min_success_count=1,
                    )
                    proc_mem.record_success(cache_key)

            usage = upstream_data.get("usage", {})
            tok.record_turn(
                turn_id=uuid.uuid4().hex[:12],
                model_name=model,
                prompt_tokens=int(usage.get("prompt_tokens", 0)),
                completion_tokens=int(usage.get("completion_tokens", 0)),
                is_cache_hit=False,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            )
            span.set_attribute(GenAIAttributes.DECISION_REUSED, False)

            return JSONResponse(
                upstream_data,
                headers={"X-Semantic-Harness-Cache": "MISS"},
            )

    return Starlette(routes=[
        Route("/health", health, methods=["GET"]),
        Route("/metrics", prometheus_metrics, methods=["GET"]),
        Route("/v1/models", list_models, methods=["GET"]),
        Route("/v1/chat/completions", chat_completions, methods=["POST"]),
    ])
