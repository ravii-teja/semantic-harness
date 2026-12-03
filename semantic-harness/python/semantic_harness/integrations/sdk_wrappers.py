"""Drop-In SDK Wrappers for OpenAI, Anthropic, and LiteLLM.

Allows existing production applications to adopt Semantic Harness in 1 line:
    from openai import OpenAI
    from semantic_harness import wrap

    client = wrap(OpenAI())
"""
from __future__ import annotations

import inspect
import json
import time
import uuid
from types import SimpleNamespace
from typing import Any

from pydantic import BaseModel

from semantic_harness.compiler.trace_compiler import TrajectoryCompiler
from semantic_harness.core.tokenomics import TokenomicsTracker
from semantic_harness.memory.procedural import ProceduralMemory, ReuseStatus
from semantic_harness.semantics.c2c import C2CValidator, extract_json
from semantic_harness.telemetry.metrics import MetricsCollector, get_metrics_collector
from semantic_harness.telemetry.tracing import GenAIAttributes, SemanticTracer, get_tracer


def _extract_last_user_intent(messages: list[dict[str, Any]] | Any) -> str:
    """Extract canonical intent string from OpenAI/Anthropic messages payload."""
    if not messages:
        return ""
    for msg in reversed(messages):
        if isinstance(msg, dict) and msg.get("role") == "user":
            content = msg.get("content", "")
            if isinstance(content, list):
                return " ".join(
                    str(p.get("text", "")) for p in content if isinstance(p, dict)
                ).strip()
            return str(content).strip()
    last = messages[-1]
    return str(last.get("content", "")) if isinstance(last, dict) else str(last)


def _build_cached_openai_response(content: str, model: str) -> Any:
    """Construct an OpenAI ChatCompletion-compatible response object with 0 tokens billed."""
    return SimpleNamespace(
        id=f"chatcmpl-sh-{uuid.uuid4().hex[:12]}",
        object="chat.completion",
        created=int(time.time()),
        model=model,
        choices=[
            SimpleNamespace(
                index=0,
                finish_reason="stop",
                message=SimpleNamespace(role="assistant", content=content, tool_calls=None),
            )
        ],
        usage=SimpleNamespace(prompt_tokens=0, completion_tokens=0, total_tokens=0),
        _semantic_harness_hit=True,
    )


def _build_cached_anthropic_response(content: str, model: str) -> Any:
    """Construct an Anthropic Message-compatible response object with 0 tokens billed."""
    return SimpleNamespace(
        id=f"msg_sh_{uuid.uuid4().hex[:12]}",
        type="message",
        role="assistant",
        model=model,
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text=content)],
        usage=SimpleNamespace(input_tokens=0, output_tokens=0),
        _semantic_harness_hit=True,
    )


class _HarnessWrapperContext:
    """Shared state for wrapped SDK clients."""

    def __init__(
        self,
        memory: ProceduralMemory | None = None,
        compiler: TrajectoryCompiler | None = None,
        tokenomics: TokenomicsTracker | None = None,
        tracer: SemanticTracer | None = None,
        metrics: MetricsCollector | None = None,
        tenant_id: str = "__default__",
        require_reliable: bool = False,
        max_retries: int = 2,
        policy_engine: Any = None,
    ) -> None:
        self.memory = memory or ProceduralMemory()
        self.compiler = compiler or TrajectoryCompiler()
        self.validator = C2CValidator()
        self.tokenomics = tokenomics or TokenomicsTracker()
        self.tracer = tracer or get_tracer()
        self.metrics = metrics or get_metrics_collector()
        self.tenant_id = tenant_id
        self.require_reliable = require_reliable
        self.max_retries = max_retries
        self.policy_engine = policy_engine


def wrap_openai(
    client: Any,
    memory: ProceduralMemory | None = None,
    response_model: type[BaseModel] | None = None,
    tenant_id: str = "__default__",
    require_reliable: bool = False,
    max_retries: int = 2,
    policy_engine: Any = None,
    tokenomics: TokenomicsTracker | None = None,
) -> Any:
    """Wrap an OpenAI or AsyncOpenAI client with procedural caching and C2C healing."""
    ctx = _HarnessWrapperContext(
        memory=memory,
        tokenomics=tokenomics,
        tenant_id=tenant_id,
        require_reliable=require_reliable,
        max_retries=max_retries,
        policy_engine=policy_engine,
    )
    completions = client.chat.completions
    orig_create = completions.create
    is_async = inspect.iscoroutinefunction(orig_create)

    def _lookup_hit(model: str, messages: list[dict[str, Any]], active_tenant: str) -> Any | None:
        intent = _extract_last_user_intent(messages)
        if not intent:
            return None
        cache_key = f"openai:{model}:{intent}"
        cached, exp = ctx.memory.explain_lookup(
            intent=cache_key,
            tenant_id=active_tenant,
            require_reliable=ctx.require_reliable,
            fail_closed=False if active_tenant == "__default__" else True,
            policy_engine=ctx.policy_engine,
        )
        if not cached or not exp.is_reused:
            return None
        content = ctx.memory.execute_reused(
            cached,
            inputs=exp.extracted_params or None,
            compiler=ctx.compiler,
        )
        content_str = json.dumps(content) if isinstance(content, (dict, list)) else str(content)
        est_tokens = max(1, (len(intent) + len(content_str)) // 4)
        ctx.tokenomics.record_turn(
            turn_id=cached.intent_hash,
            model_name=model,
            prompt_tokens=est_tokens // 2,
            completion_tokens=est_tokens - est_tokens // 2,
            cached_tokens=est_tokens,
            is_cache_hit=True,
        )
        ctx.metrics.record_cache_hit("openai.chat.completions")
        return content_str

    def _record_success(model: str, intent: str, content: str, active_tenant: str, prompt_tok: int, comp_tok: int) -> None:
        if not intent:
            return
        cache_key = f"openai:{model}:{intent}"
        ctx.memory.compile(
            intent=cache_key,
            trajectory=content,
            tenant_id=active_tenant,
            min_success_count=1,
        )
        ctx.memory.record_success(cache_key)
        ctx.tokenomics.record_turn(
            turn_id=uuid.uuid4().hex[:12],
            model_name=model,
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            is_cache_hit=False,
        )

    if is_async:
        async def async_create(*args: Any, **kwargs: Any) -> Any:
            model = str(kwargs.get("model", "gpt-4o"))
            messages = list(kwargs.get("messages", []))
            orig_intent = _extract_last_user_intent(messages)
            schema = kwargs.pop("response_model", response_model)
            active_tenant = kwargs.pop("tenant_id", ctx.tenant_id)

            if kwargs.get("stream"):
                return await orig_create(*args, **kwargs)

            with ctx.tracer.span("openai.chat.completions.create") as span:
                hit_content = _lookup_hit(model, messages, active_tenant)
                if hit_content is not None:
                    span.record_procedural_decision(
                        reused=True,
                        tenant_id=active_tenant,
                        status=ReuseStatus.REUSED.value,
                    )
                    return _build_cached_openai_response(hit_content, model)

                resp = await orig_create(*args, **kwargs)
                raw_content = resp.choices[0].message.content or ""

                if schema is not None:
                    for _ in range(ctx.max_retries):
                        try:
                            parsed = extract_json(raw_content)
                            val = ctx.validator.validate(parsed, schema)
                            if val.valid:
                                raw_content = json.dumps(val.data.model_dump())
                                resp.choices[0].message.content = raw_content
                                break
                            retry_msg = val.retry_prompt
                        except ValueError as err:
                            retry_msg = f"Invalid JSON ({err}). Reply ONLY with JSON."
                        messages.append({"role": "assistant", "content": raw_content})
                        messages.append({"role": "user", "content": retry_msg})
                        kwargs["messages"] = messages
                        resp = await orig_create(*args, **kwargs)
                        raw_content = resp.choices[0].message.content or ""

                usage = getattr(resp, "usage", None)
                p_tok = getattr(usage, "prompt_tokens", 0) or 0
                c_tok = getattr(usage, "completion_tokens", 0) or 0
                _record_success(model, orig_intent, raw_content, active_tenant, p_tok, c_tok)
                span.set_attribute(GenAIAttributes.DECISION_REUSED, False)
                return resp

        completions.create = async_create
    else:
        def sync_create(*args: Any, **kwargs: Any) -> Any:
            model = str(kwargs.get("model", "gpt-4o"))
            messages = list(kwargs.get("messages", []))
            orig_intent = _extract_last_user_intent(messages)
            schema = kwargs.pop("response_model", response_model)
            active_tenant = kwargs.pop("tenant_id", ctx.tenant_id)

            if kwargs.get("stream"):
                return orig_create(*args, **kwargs)

            with ctx.tracer.span("openai.chat.completions.create") as span:
                hit_content = _lookup_hit(model, messages, active_tenant)
                if hit_content is not None:
                    span.record_procedural_decision(
                        reused=True,
                        tenant_id=active_tenant,
                        status=ReuseStatus.REUSED.value,
                    )
                    return _build_cached_openai_response(hit_content, model)

                resp = orig_create(*args, **kwargs)
                raw_content = resp.choices[0].message.content or ""

                if schema is not None:
                    for _ in range(ctx.max_retries):
                        try:
                            parsed = extract_json(raw_content)
                            val = ctx.validator.validate(parsed, schema)
                            if val.valid:
                                raw_content = json.dumps(val.data.model_dump())
                                resp.choices[0].message.content = raw_content
                                break
                            retry_msg = val.retry_prompt
                        except ValueError as err:
                            retry_msg = f"Invalid JSON ({err}). Reply ONLY with JSON."
                        messages.append({"role": "assistant", "content": raw_content})
                        messages.append({"role": "user", "content": retry_msg})
                        kwargs["messages"] = messages
                        resp = orig_create(*args, **kwargs)
                        raw_content = resp.choices[0].message.content or ""

                usage = getattr(resp, "usage", None)
                p_tok = getattr(usage, "prompt_tokens", 0) or 0
                c_tok = getattr(usage, "completion_tokens", 0) or 0
                _record_success(model, orig_intent, raw_content, active_tenant, p_tok, c_tok)
                span.set_attribute(GenAIAttributes.DECISION_REUSED, False)
                return resp

        completions.create = sync_create

    client._semantic_harness_context = ctx
    return client


def wrap_anthropic(
    client: Any,
    memory: ProceduralMemory | None = None,
    tenant_id: str = "__default__",
    require_reliable: bool = False,
    policy_engine: Any = None,
    tokenomics: TokenomicsTracker | None = None,
) -> Any:
    """Wrap an Anthropic or AsyncAnthropic client with procedural caching & OTel telemetry."""
    ctx = _HarnessWrapperContext(
        memory=memory,
        tokenomics=tokenomics,
        tenant_id=tenant_id,
        require_reliable=require_reliable,
        policy_engine=policy_engine,
    )
    orig_create = client.messages.create
    is_async = inspect.iscoroutinefunction(orig_create)

    def _extract_text(resp: Any) -> str:
        blocks = getattr(resp, "content", []) or []
        return "".join(getattr(b, "text", "") for b in blocks if getattr(b, "type", "text") == "text")

    if is_async:
        async def async_create(*args: Any, **kwargs: Any) -> Any:
            model = str(kwargs.get("model", "claude-3-5-sonnet"))
            messages = list(kwargs.get("messages", []))
            active_tenant = kwargs.pop("tenant_id", ctx.tenant_id)
            intent = _extract_last_user_intent(messages)
            cache_key = f"anthropic:{model}:{intent}"

            with ctx.tracer.span("anthropic.messages.create") as span:
                if intent:
                    cached, exp = ctx.memory.explain_lookup(
                        intent=cache_key,
                        tenant_id=active_tenant,
                        require_reliable=ctx.require_reliable,
                        fail_closed=False if active_tenant == "__default__" else True,
                        policy_engine=ctx.policy_engine,
                    )
                    if cached and exp.is_reused:
                        span.record_procedural_decision(reused=True, tenant_id=active_tenant, status="reused")
                        ctx.metrics.record_cache_hit("anthropic.messages")
                        return _build_cached_anthropic_response(str(cached.trajectory), model)

                resp = await orig_create(*args, **kwargs)
                text = _extract_text(resp)
                if intent and text:
                    ctx.memory.compile(intent=cache_key, trajectory=text, tenant_id=active_tenant, min_success_count=1)
                    ctx.memory.record_success(cache_key)
                span.set_attribute(GenAIAttributes.DECISION_REUSED, False)
                return resp

        client.messages.create = async_create
    else:
        def sync_create(*args: Any, **kwargs: Any) -> Any:
            model = str(kwargs.get("model", "claude-3-5-sonnet"))
            messages = list(kwargs.get("messages", []))
            active_tenant = kwargs.pop("tenant_id", ctx.tenant_id)
            intent = _extract_last_user_intent(messages)
            cache_key = f"anthropic:{model}:{intent}"

            with ctx.tracer.span("anthropic.messages.create") as span:
                if intent:
                    cached, exp = ctx.memory.explain_lookup(
                        intent=cache_key,
                        tenant_id=active_tenant,
                        require_reliable=ctx.require_reliable,
                        fail_closed=False if active_tenant == "__default__" else True,
                        policy_engine=ctx.policy_engine,
                    )
                    if cached and exp.is_reused:
                        span.record_procedural_decision(reused=True, tenant_id=active_tenant, status="reused")
                        ctx.metrics.record_cache_hit("anthropic.messages")
                        return _build_cached_anthropic_response(str(cached.trajectory), model)

                resp = orig_create(*args, **kwargs)
                text = _extract_text(resp)
                if intent and text:
                    ctx.memory.compile(intent=cache_key, trajectory=text, tenant_id=active_tenant, min_success_count=1)
                    ctx.memory.record_success(cache_key)
                span.set_attribute(GenAIAttributes.DECISION_REUSED, False)
                return resp

        client.messages.create = sync_create

    client._semantic_harness_context = ctx
    return client


class SemanticHarnessLiteLLMCallback:
    """Drop-in callback/hook handler for LiteLLM (`litellm.callbacks = [...]`)."""

    def __init__(
        self,
        memory: ProceduralMemory | None = None,
        tokenomics: TokenomicsTracker | None = None,
        tenant_id: str = "__default__",
    ) -> None:
        self.memory = memory or ProceduralMemory()
        self.tokenomics = tokenomics or TokenomicsTracker()
        self.tenant_id = tenant_id

    def log_success_event(
        self,
        kwargs: dict[str, Any],
        response_obj: Any,
        start_time: float,
        end_time: float,
    ) -> None:
        model = str(kwargs.get("model", "unknown"))
        messages = kwargs.get("messages", [])
        intent = _extract_last_user_intent(messages)
        if not intent:
            return
        try:
            content = response_obj.choices[0].message.content
        except Exception:
            content = str(response_obj)
        if content:
            key = f"litellm:{model}:{intent}"
            self.memory.compile(intent=key, trajectory=content, tenant_id=self.tenant_id, min_success_count=1)
            self.memory.record_success(key)

        usage = getattr(response_obj, "usage", None)
        p_tok = getattr(usage, "prompt_tokens", 0) or 0
        c_tok = getattr(usage, "completion_tokens", 0) or 0
        self.tokenomics.record_turn(
            turn_id=uuid.uuid4().hex[:12],
            model_name=model,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            latency_ms=(end_time - start_time) * 1000.0,
        )


def wrap(client: Any, **kwargs: Any) -> Any:
    """Auto-detect OpenAI, Anthropic, or callable client and wrap with Semantic Harness."""
    if hasattr(client, "chat") and hasattr(client.chat, "completions"):
        return wrap_openai(client, **kwargs)
    if hasattr(client, "messages") and hasattr(client.messages, "create"):
        return wrap_anthropic(client, **kwargs)
    raise TypeError(
        f"Unsupported client type '{type(client).__name__}'. Expected OpenAI or Anthropic client."
    )
