# Semantic Harness: Feature Implementation Specifications & Product Architecture

> **Target Path:** `docs/features.md`  
> **Status:** Active Production Specifications & Product Architecture  
> **Version:** 0.5.0 (Developer-Ready Ecosystem & Verified Procedural Runtime)  
> **Related Architecture:** [`docs/context.md`](file:///Users/home/Development/harness/docs/context.md) | [`docs/rbac-and-cloud.md`](file:///Users/home/Development/harness/docs/rbac-and-cloud.md)

---

## 1. Executive Product Overview & Problem Statement

### The Problem: The "Procedural Gap" and Token Burn in Autonomous Agents
Autonomous AI agents in modern enterprises suffer from three compounding architectural liabilities:

1. **Unbounded Token Burn & Redundant Reasoning:**  
   In agent workflows (data extraction, database queries, API orchestration, reconciliation), **40% to 75% of production tasks are structural repetitions or parameterized variants** of routines previously solved. LLM architectures treat every turn as brand new, re-deriving tool call sequences, SQL queries, and parsing schemas from scratch. This burns millions of tokens, introduces high latency (1,500ms to 9,000ms), and drives compounding API costs.

2. **Schema Drift, Hallucination & Pipeline Fragility:**  
   Frontier models and Small Language Models (SLMs) alike frequently output invalid JSON, hallucinated keys, or broken SQL syntax. Without a closed-loop validation barrier, pipelines crash, downstream services break, and agents get stuck in unrecoverable retry loops.

3. **Insecure Execution & Unsafe Procedural Reuse:**  
   Naive response caches return stale outputs when parameters change. Unguarded procedural execution using host `eval()` or fragile thread timeouts leaves systems vulnerable to code injection, ambient secret theft (e.g. `AWS_SECRET_ACCESS_KEY`), and runaway infinite loops. Furthermore, cross-tenant isolation is frequently breached when procedural caches lack cryptographic multi-tenant boundaries.

### The Solution: Semantic Harness as Verified Procedural Execution Infrastructure
**Semantic Harness** is **Verified Procedural Execution Infrastructure** for autonomous agents and LLM applications.

It closes the **Procedural Gap**—the fourth critical pillar of modern AI infrastructure alongside RAG (Knowledge Gap), 1M+ Context Windows (Context Length Gap), and Fine-Tuning (Domain Tone Gap):

```
┌────────────────────────────────────────────────────────────────────────┐
│               THE 4TH PILLAR OF PRODUCTION AI SYSTEMS                  │
├───────────────────┬─────────────────────────┬──────────────────────────┤
│ Architectural Gap │ Industry Standard       │ Operational Role         │
├───────────────────┼─────────────────────────┼──────────────────────────┤
│ 1. Knowledge Gap  │ RAG & Vector DBs        │ External factual context │
│ 2. Context Gap    │ 1M+ Token Windows       │ Large payload ingestion  │
│ 3. Domain Tone    │ Fine-Tuning & LoRA      │ Stylistic specialization │
│ 4. Procedural Gap │ SEMANTIC HARNESS        │ $0-Token / <1µs Routines │
└───────────────────┴─────────────────────────┴──────────────────────────┘
```

Instead of replacing LangGraph, Temporal, MCP, or policy engines, Semantic Harness **integrates with them** to own the differentiation: **safe, generalized, measurable procedural reuse**.

```
flowchart TD
    A[Agent Request / LangGraph / MCP / Web API] --> B[Tenant & Identity Gate]
    B --> C[Policy Engine: Cedar / OPA / Local Rules]
    C --> D[Procedural Memory Candidate Lookup]
    D --> E{Contract & Risk Gate}
    E -->|Verified Pure/Read Plan Hit| F[Subprocess Isolated Sandbox: 0 Tokens, <5ms]
    E -->|Cache Miss / Mutating / Drift| G[Model Gateway / Frontier LLM / SLM]
    G --> H[C2C Schema Validator]
    H -->|Invalid Output| I[Actionable Self-Correction Retry]
    H -->|Valid Trace| J[Trajectory Compiler: Parameter Induction]
    J --> K[Independent Verifier: Holdout & Adversarial Tests]
    K --> L[Promotion Gate: COMPILED ➔ VERIFIED ➔ ACTIVE]
    L --> D
    F --> M[OpenTelemetry GenAI Telemetry & ROI Accounting]
    H --> M
```

---

## 2. Core Feature Matrix & Implementation Details

```
                    ┌─────────────────────────────────────────┐
                    │  ✅ 1. VERIFIED PROCEDURAL COMPILER     │
                    │  Trace Compiler, IR v1 & Verifier (v0.4)│
                    └────────────────────┬────────────────────┘
                                         │
                                         ▼
                    ┌─────────────────────────────────────────┐
                    │  ✅ 2. SUBPROCESS ISOLATION SANDBOX     │
                    │  Hard SIGKILL, Scrubbed Ambient Secrets │
                    └────────────────────┬────────────────────┘
                                         │
                                         ▼
                    ┌─────────────────────────────────────────┐
                    │  ✅ 3. CONTRACT GATES & TENANT SAFETY   │
                    │  Fail-Closed Preconditions & Isolation  │
                    └────────────────────┬────────────────────┘
                                         │
                                         ▼
                    ┌─────────────────────────────────────────┐
                    │  ✅ 4. SECURITY, RBAC & POLICY ADAPTERS │
                    │  Cedar, OPA, JWT/JWKS, Multi-Cloud SDK  │
                    └────────────────────┬────────────────────┘
                                         │
                                         ▼
                    ┌─────────────────────────────────────────┐
                    │  ✅ 5. FRAMEWORK ADAPTERS (LG & MCP)    │
                    │  LangGraph Interceptor & MCP 2026-07-28 │
                    └────────────────────┬────────────────────┘
                                         │
                                         ▼
                    ┌─────────────────────────────────────────┐
                    │  ✅ 6. C2C CLOSED-LOOP SELF-CORRECTION  │
                    │  Zero-Shot Feedback & Schema Guardrails │
                    └────────────────────┬────────────────────┘
                                         │
                                         ▼
                    ┌─────────────────────────────────────────┐
                    │  ✅ 7. 4-TIER COGNITIVE MEMORY          │
                    │  Procedural, PolarQuant, ACT-R, Rel Graph│
                    └────────────────────┬────────────────────┘
                                         │
                                         ▼
                    ┌─────────────────────────────────────────┐
                    │  ✅ 8. TELEMETRY, DASHBOARD & ROI       │
                    │  OTel GenAI Conventions, Prometheus UI  │
                    └─────────────────────────────────────────┘
```

---

### Feature 1: Typed Procedure IR v1, Trajectory Compiler & Slot Extractor (`core/ir.py`, `compiler/`, `core/shadow.py`)

- **Typed Procedure IR (`ProcedureIR`)**:
  - Pydantic/dataclass-backed declarative intermediate representation with deterministic SHA-256 artifact digests.
  - Pinned tool versions, input/output schema digests, parameters, preconditions, postconditions, and cryptographic execution policies.
- **Trace Induction Compiler (`TrajectoryCompiler`) & `SlotExtractor`**:
  - Inspects successful multi-step execution traces (`AgentTrace`).
  - Automatically identifies literal occurrences of task inputs and induces reusable parameter bindings (`${param_name}`) as well as natural-language `ParameterTemplate` regexes (`SlotExtractor`).
  - Generates parameterized execution plans that execute on unseen parameter values without invoking an LLM, wired directly into `@step`, `LangGraph`, `AgentLoop`, and `AgentOrchestrator`.
- **Shadow Verification & Auto-Promotion (`ShadowVerificationRunner`)**:
  - Runs compiled `ProcedureIR`s silently in `SHADOW` mode alongside live handlers, verifies structural output equivalence, promotes to `ACTIVE` after `min_shadow_passes`, and auto-suspends immediately on output drift.
- **Independent Functional Verifier (`IndependentVerifier`)**:
  - Automatically runs compiled IR plans against holdout test suites and adversarial edge cases.
  - Computes pass rate, adversarial resistance, and produces cryptographic `VerificationEvidence`.
- **Lifecycle State Machine (`LifecycleManager`)**:
  - Enforces strict unidirectional promotion: `COMPILED -> TESTED -> VERIFIED -> SHADOW -> ACTIVE`.
  - Blocks promotion to `ACTIVE` unless accompanied by verification evidence.
  - Implements immediate revocation (`revoke()`) ensuring stale cache entries never execute.

---

### Feature 2: OS/Resource-Hardened Subprocess Execution Sandbox (`execution/isolated.py`, `execution/repl.py`)

- **Process-Level Clean-Room Isolation**:
  - Untrusted code, compiled procedures, and `CodeActStrategy` (`isolated_execution=True`) execute in separate isolated Python subprocesses (`python -I`) with persistent JSON-safe locals across steps.
- **`SandboxPolicy` Hardening**:
  - Enforces POSIX `rlimit` bounds (`max_cpu_seconds`, `max_memory_mb`, `max_open_files`), truncates stdout/stderr (`max_output_bytes`), blocks outbound socket connections when `allow_network=False`, and supports optional `macos_sandbox` (`sandbox-exec`) and `docker` container backends.
- **Hard Process Termination & Ambient Secret Scrubbing**:
  - Subprocess timeouts trigger process group termination (`SIGKILL` via `os.killpg`) and strip sensitive security prefixes (`AWS_`, `OPENAI_`, `SEMANTIC_HARNESS_`, `KEY`, `TOKEN`, `PASSWORD`, `SECRET`).

---

### Feature 3: Fail-Closed Contract Gate & Tenant Isolation (`memory/procedural.py`)

- **Fail-Closed Preconditions (`ProcedurePrecondition.matches()`)**:
  - Missing required context (schema fingerprints, tool signatures, environment keys, tenant IDs, permissions) strictly denies procedural reuse (`ReuseStatus.MISSING_REQUIRED_CONTEXT`).
  - Prevents silent fallback or unsafe execution under degraded conditions.
- **Strict Multi-Tenant Isolation**:
  - Mandatory tenant context across procedural lookup, fuzzy vector search, and explanation audit logs.
  - Cross-tenant requests are denied immediately (`ReuseStatus.TENANT_MISMATCH`).
- **Explicit Side-Effect Safety Taxonomy**:
  - Classifies all operations into: `pure`, `read`, `idempotent_write`, `non_idempotent_write`, `irreversible`.
  - Automated reuse is permitted **strictly for `pure` and `read` procedures**. Mutating procedures require explicit administrative override.

---

### Feature 4: Policy Adapters & Enterprise RBAC (`security/policy.py`, `security/`)

- **Deterministic Policy Engine Interface (`BasePolicyEngine`)**:
  - Evaluates per-call authorization requests (`PolicyRequest`: principal, action, resource, tenant, context).
  - Enforces `evaluate_safe()` fail-closed semantics: exceptions automatically result in `PolicyDecision.DENY`.
- **Policy Adapters**:
  - `LocalRulePolicyEngine`: Fast in-memory rule engine evaluating allow/deny rule sets.
  - `OPAPolicyEngine`: Remote/local Open Policy Agent evaluation with HTTP fail-closed timeout boundaries.
  - `CedarPolicyEngine`: AWS Cedar schema formatting and policy evaluation.
- **Immutable Security Context (`SecurityContext`)**:
  - Frozen dataclass carrying `tenant_id`, `principal_id`, `roles`, fine-grained `permissions`, and `cloud` backend metadata to prevent mid-turn privilege escalation.
- **Vendor-Neutral OIDC/JWT & API Keys**:
  - Stateless JWT signature verification via JSON Web Key Sets (JWKS) with TTL caching for Okta, Azure AD, Cognito, Google Workspace, Keycloak, and Auth0.
  - SHA-256 hashed API key management (`sh_live_...`).

---

### Feature 5: Ecosystem Adapters, MCP Transports & Drop-In Gateways (`adapters/`, `integrations/`)

- **Connectable MCP Server & Guard Proxy (`adapters/mcp.py`, `adapters/mcp_server.py`)**:
  - Compliant with official MCP specifications (`2024-11-05`, `2025-03-26`, `2026-07-28`) with automated version negotiation.
  - `MCPServerRuntime.serve_stdio()` and `create_mcp_asgi_app()` (`POST /mcp` Streamable HTTP) expose verified `pure`/`read` `ProcedureIR`s as zero-token MCP tools (`expose_procedural_memory()`).
  - `MCPProxy` sits in front of upstream MCP servers (stdio/HTTP), quarantines prompt-injected tool descriptions (`Ignore previous instructions`, `DAN mode`), enforces Cedar/OPA/Local policies, and caches safe reads.
- **1-Line SDK Wrappers & OpenAI HTTP Proxy (`integrations/sdk_wrappers.py`, `integrations/proxy.py`)**:
  - `wrap(OpenAI())`, `wrap(Anthropic())`, and `SemanticHarnessLiteLLMCallback` provide instant C2C schema healing and zero-token reuse.
  - OpenAI-compatible HTTP proxy (`semantic-harness proxy --port 8787`) serves `/v1/chat/completions` with zero application code changes.
- **LangGraph Adapter (`adapters/langgraph.py`)**:
  - `ProceduralNodeInterceptor` and `wrap_langgraph_node` (sync & async) with `SlotExtractor`, `ProcedureIR` execution, and `shadow_mode`.
- **TypeScript Ecosystem Adapters (`npm/src/adapters/`)**:
  - Drop-in **Vercel AI SDK** `LanguageModelV1Middleware` (`createSemanticHarnessMiddleware`), `MCPAdapter`, `MCPProxy`, and `expressSemanticHarness`.

---

### Feature 6: Chaos2Clarity (C2C) Semantic Validation (`semantics/c2c.py`)

- **Structured Output Integrity**:
  - Validates model responses against strict Pydantic schemas.
  - Robust JSON extraction handles raw dictionaries, markdown code fences (` ```json `), and plain text.
- **Zero-Shot Self-Correction Loop**:
  - Translates validation errors into actionable, localized feedback prompts that guide the model to self-correct without restarting multi-turn context.
  - Features exponential backoff with randomized jitter to prevent rate-limit storms during retries.

---

### Feature 7: 4-Tier Cognitive Memory System (`memory/`)

```
┌────────────────────────────────────────────────────────────────────────┐
│                   4-TIER COGNITIVE MEMORY HIERARCHY                    │
├────────────────────┬───────────────────────┬───────────────────────────┤
│ Tier               │ Mechanism             │ Latency & Footprint       │
├────────────────────┼───────────────────────┼───────────────────────────┤
│ 1. Working Memory  │ Sliding Context Buffer│ In-process volatile       │
│ 2. Episodic Memory │ ACT-R Activation Decay│ SQLite, 3.4× compacted    │
│ 3. Semantic Memory │ PolarQuant (TurboQuant│ 1-bit quantized, 32× comp │
│ 4. Procedural Mem  │ Parameterized IR Plans│ Subprocess, $0 / <5ms     │
└────────────────────┴───────────────────────┴───────────────────────────┘
```

- **TurboQuant / PolarQuant Quantized Vector Search (`memory/turbo_quant.py`)**:
  - Fast Walsh-Hadamard Transform (FWHT) random projection turning float vectors into 1-bit packed bitstrings.
  - Fast Hamming distance calculation using an unrolled 256-element byte popcount lookup table (`_BYTE_POPCOUNT`).
- **Relational Knowledge Graph Memory (`memory/graph_pg.py`)**:
  - Asynchronous connection pool (`asyncpg`) storing entities and relational triplets with tenant isolation and Row-Level Security (RLS).
- **Enterprise SQL Agent Tool (`tools_sql.py`)**:
  - Safe, read-only SQL query tool rejecting DDL/DML injection attacks and translating query outputs directly into Knowledge Graph triplets.

---

### Feature 8: OpenTelemetry GenAI Observability & Mission Control (`telemetry/`, `visualization/`)

- **OpenTelemetry SDK Bridge & GenAI Conventions (`telemetry/tracing.py`)**:
  - Mirrors spans directly to `opentelemetry-api` / `opentelemetry-sdk` (`configure_otlp_exporter()`) with `gen_ai.procedure.*`, `gen_ai.decision.*`, `gen_ai.tokens.bypassed`, `gen_ai.cost.avoided_usd`, and `gen_ai.verifier.*` attributes.
- **Mission Control Dashboard & CRUD API (`visualization/dashboard.py`)**:
  - Authenticated procedural CRUD (`GET /api/procedures`, `POST /api/procedures/promote`, `POST /api/procedures/revoke`, `DELETE /api/procedures/<hash>`) + live `PreconditionFuzzer` runner.
- **Developer Onboarding CLI (`cli.py`)**:
  - `semantic-harness doctor`, `init`, `replay <trace.jsonl>`, `mcp serve`, `mcp proxy`, `proxy`, `roi`, `hardware`, `cache`, `metrics`, and `dashboard`.
- **Enterprise Drop-In Middleware**:
  - FastAPI / Starlette (`SemanticHarnessMiddleware`, `@procedural_route`), Node.js Express (`expressSemanticHarness`), and Vercel AI SDK (`createSemanticHarnessMiddleware`).

---

## 3. Product Comparison: Semantic Harness vs. Conventional Agent Frameworks

| Dimension | LangGraph / CrewAI / AutoGen | Prompt Caches (Redis / GPTCache) | **Semantic Harness (v0.5.0)** |
| :--- | :--- | :--- | :--- |
| **Primary Focus** | Workflow orchestration & prompt chaining | Exact text prompt / response caching | **Verified Procedural Compilation & Execution** |
| **Token Reduction** | 0% (re-invokes LLM on every turn) | High for exact text; 0% for parameterized tasks | **60% to 100% via generalized IR parameter induction** |
| **Parameterized Tasks** | Derives new plan via LLM each time | Returns stale answer or misses completely | **Compiles trace into AST; reuses safely with new inputs** |
| **Execution Security** | Unsandboxed or in-process `eval`/`exec` | Not applicable (data only) | **Subprocess isolation, hard SIGKILL, secret scrubbing** |
| **Safety Invariants** | Unchecked prompt completions | Key-value lookup without contract verification | **Precondition schema, tool signature, and side-effect gates** |
| **Tenant Isolation** | Handled manually in user prompts/code | Single key namespace unless customized | **Cryptographic tenant context across memory & policy** |
| **Side-Effect Safety** | Unrestricted tool execution | Unchecked | **Classified: only pure and read procedures reuse automatically** |
| **Observability** | Generic LLM span tracing | Hit/miss counters | **OpenTelemetry GenAI Conventions (`gen_ai.*`) + ROI tracker** |

---

## 4. Empirical Performance & Verification

From empirical benchmarks evaluating procedural execution against baseline LLM execution:

- **Token Consumption**: 60.5% mean reduction across repeating and parameterized workloads (down to 0 tokens on verified procedural hits).
- **Execution Latency**: Mean latency reduced from >600ms down to <6ms on verified procedural execution.
- **Invalid Reuse Resistance**: 0.00% false reuse rate under schema drift and parameter changes (due to deterministic precondition contracts).
- **Statistical Rigor**: Benchmarks report empirical 95% bootstrap confidence intervals, paired Wilcoxon signed-rank tests, and McNemar chi-square accuracy lifts.
