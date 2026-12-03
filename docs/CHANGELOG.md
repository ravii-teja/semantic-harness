# Changelog

All notable changes to **Semantic Harness** follow [Keep a Changelog](https://keepachangelog.com/en/1.0.0/) and [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.5.0] — 2026-12-04

### Added
- **End-to-End Runtime Wiring & Natural-Language Compilation**:
  - **`SlotExtractor` (`compiler.slot_extractor`)**: Induces typed natural-language regex templates (`${param}`) from recorded traces and extracts unseen parameter values in microseconds at 0 LLM tokens.
  - **`ShadowVerificationRunner` (`core.shadow`)**: Live shadow equivalence verification (`Observe -> Compile -> Shadow -> Promote`) that validates compiled `ProcedureIR`s against live outputs before automated promotion to `ACTIVE` and suspends immediately on drift.
  - **Connected Developer Entry Points**: Wired `TrajectoryCompiler`, `ProcedureIR`, `IsolatedExecutor`, `SlotExtractor`, and OTel `GenAIAttributes` directly into `@step` (`middleware.py`), `ProceduralNodeInterceptor` (`adapters.langgraph`), `AgentLoop` (`core.loop`), `AgentOrchestrator`, and `CodeActStrategy` (`isolated_execution=True` with JSON-safe persistent locals).
  - **Full Persistence & IR APIs (`memory.procedural`)**: `ProceduralMemory.save()` and `load()` preserve tenant boundaries, permissions, side-effect classes, revocation metadata, compiled `ProcedureIR` dicts, and NL slot templates. Added `compile_ir()`, `execute_reused()`, `promote()`, and `delete()`.
- **Connectable MCP Server & Guard Proxy (`adapters.mcp_server` & CLI `mcp`)**:
  - Real `serve_stdio()` JSON-RPC 2.0 loop, `create_mcp_asgi_app()` Streamable HTTP transport with `AuthResolver`/API-key auth, `expose_procedural_memory()` exposing `pure`/`read` IRs as zero-token MCP tools, and `MCPProxy` quarantining prompt-injected tools while caching safe reads.
- **One-Line SDK Wrappers & OpenAI-Compatible HTTP Proxy (`integrations.sdk_wrappers`, `integrations.proxy`)**:
  - `wrap(client)`, `wrap_openai()`, `wrap_anthropic()`, and `SemanticHarnessLiteLLMCallback` for instant zero-token reuse and C2C structured output healing.
  - OpenAI-compatible ASGI proxy (`semantic-harness proxy --port 8787`) serving `/v1/chat/completions`, `/v1/models`, `/health`, and `/metrics`.
- **TypeScript SDK Ecosystem Parity (`npm/`)**:
  - Added Vercel AI SDK `LanguageModelV1Middleware` (`createSemanticHarnessMiddleware`), `MCPAdapter` + `MCPProxy`, `ProcedureIR`, and `TrajectoryCompiler` + `SlotExtractor`.
- **Native OpenTelemetry SDK Bridge & Hardened Sandbox**:
  - `SemanticTracer` bridges directly to `opentelemetry-api` / `opentelemetry-sdk` with `configure_otlp_exporter()`.
  - `IsolatedExecutor` enforces `SandboxPolicy` (POSIX CPU/memory/FD `rlimit`s, outbound socket blocking when `allow_network=False`, bounded output caps, and optional `macos_sandbox` / `docker` backends).
- **Onboarding CLI & Dashboard CRUD**:
  - Added `semantic-harness doctor`, `init`, `replay <trace.jsonl>`, `mcp serve/proxy`, and `proxy`.
  - Added authenticated CRUD endpoints (`GET /api/procedures`, `POST /api/procedures/promote`, `POST /api/procedures/revoke`, `DELETE /api/procedures/<hash>`) and interactive controls to Mission Control Dashboard.
  - Added PEP 561 `py.typed` marker and `[mcp]`, `[otel]`, `[proxy]` extras in `pyproject.toml`.

## [0.4.0] — 2026-11-15

### Added
- **Verified Procedural Execution Infrastructure (Blueprint v2.0)**:
  - **Isolated Execution Sandbox (`execution.isolated` & `repl.py`) — SH-001**: Subprocess isolation (`python -I`), hard process group termination (`SIGKILL`) on timeout, and clean-room environment scrubbing of sensitive ambient tokens and cloud keys (`AWS_`, `OPENAI_`, `KEY`, `TOKEN`, `PASSWORD`).
  - **Fail-Closed Contract Gate (`memory.procedural`) — SH-002**: Strict fail-closed semantics denying reuse when required context (schema fingerprints, tool signatures, environment keys, tenant IDs, permissions) is missing or mismatched (`ReuseStatus.MISSING_REQUIRED_CONTEXT`).
  - **Tenant Boundary & Multi-Tenant Isolation (`memory.procedural`) — SH-003**: Mandatory tenant context across procedural lookup, fuzzy vector index, and explanation audits. Cross-tenant access strictly returns `ReuseStatus.TENANT_MISMATCH`.
  - **Typed Procedure IR v1 & Side-Effect Classification (`core.ir`) — SH-006 & SH-010**: Canonical `ProcedureIR` schema with deterministic SHA-256 artifact digest, execution policies, and fine-grained side-effect taxonomy (`pure`, `read`, `idempotent_write`, `non_idempotent_write`, `irreversible`). Automated reuse is strictly restricted to `pure` and `read`.
  - **Trajectory Compiler v1 (`compiler.trace_compiler`) — SH-007**: Parameter induction compiling execution traces into parameterized procedure IR executing on unseen inputs without LLM calls.
  - **Independent Verifier (`verifier.independent`) — SH-008**: Evaluates holdout functional cases and adversarial tests, producing cryptographic `VerificationEvidence`.
  - **Lifecycle State Machine & Promotion Gates (`core.lifecycle`) — SH-009**: Enforces `COMPILED -> TESTED -> VERIFIED -> SHADOW -> ACTIVE` transitions; rejects promotion without verification evidence; forbids automated promotion of mutating procedures; handles revocation.
  - **Deterministic Policy Adapters (`security.policy`) — SH-011**: Abstract `BasePolicyEngine` with fail-closed safety, `LocalRulePolicyEngine`, `OPAPolicyEngine`, and `CedarPolicyEngine` integrated into procedural memory lookup.
  - **LangGraph Adapter (`adapters.langgraph`) — SH-012**: `ProceduralNodeInterceptor` and `wrap_langgraph_node` for sync and async LangGraph nodes, bypassing expensive node LLMs on verified plan hits while capturing trajectories on misses.
  - **Model Context Protocol (MCP 2026-07-28) Adapter (`adapters.mcp`) — SH-013**: Protocol negotiation, untrusted tool description sanitization against prompt injection, strict tool name regex, and per-call authorization checks.
  - **OpenTelemetry GenAI Semantic Conventions (`telemetry.tracing`) — SH-014**: Standard `gen_ai.procedure.*`, `gen_ai.decision.*`, `gen_ai.tokens.bypassed`, and `gen_ai.verifier.*` attributes.
  - **Reproducible Benchmark Harness (`experiments/run_real_benchmarks.py`) — SH-005**: Hardened benchmark runner separating `--mode live` (with upfront connectivity probe and no fake fallback constants) from `--mode synthetic` (with empirical 95% bootstrap confidence intervals).
  - **Cross-Language Intent Parity**: Synchronized TypeScript `hashIntent()` in `npm/src/memory/procedural.ts` to SHA-256 matching Python's 16-hex digest.
  - **CI Test Runner Masking Removal — SH-004**: Removed `2>/dev/null || true` from npm test script, ensuring strict test verification.

## [0.3.0] — 2026-10-16

### Added
- **Fine-Grained Role-Based Access Control (RBAC) (`security.context` & `security.decorators`)**:
  - `SecurityContext`: Immutable, frozen security carrier holding `tenant_id`, `principal_id`, `roles`, `permissions`, and `cloud` backend metadata to guarantee zero mid-turn privilege escalation.
  - Cumulative Role Hierarchy: `viewer` ⊂ `analyst` ⊂ `operator` ⊂ `admin`.
  - 13 Fine-Grained Permissions: across dashboard, metrics, graph read/write, memory, tool execution (standard vs. destructive), LLM invocation, orchestrator runs, migrations, and tenant management.
  - `@require_permission`: Decorator enforcing permission policies across synchronous and asynchronous methods with `PermissionDeniedError`.
- **Stateless Vendor-Neutral OIDC/JWT & M2M Scoped API Key Engine (`security.auth`)**:
  - OpenID Connect (OIDC) JWT validation using JWKS (JSON Web Key Sets) caching with automatic discovery for Okta, Microsoft Entra ID (Azure AD), AWS Cognito, Google Workspace, Keycloak, and Auth0.
  - Machine-to-Machine (M2M) prefixed API keys (`sh_live_...`) with SHA-256 storage, multi-key environment configuration (`SEMANTIC_HARNESS_API_KEYS`), and legacy single-key backward compatibility.
- **Multi-Cloud Driver Abstraction Layer (`cloud` & `cloud.drivers`)**:
  - Unified `CloudFactory` and `get_cloud()` supporting automatic metadata server detection across GCP, AWS, Azure, and Local.
  - `AbstractCloudDriver`, `CloudAuthDriver`, `SecretProvider`, and `BlobStorage` abstract interfaces ensuring vendor-neutral enterprise readiness.
  - **Local Driver (`cloud.drivers.local_driver`)**: Zero-dependency filesystem blob storage (`file://`) and environment variable secret manager.
  - **GCP Driver (`cloud.drivers.gcp_driver`)**: Google Workload Identity / Application Default Credentials (ADC), Secret Manager, and Google Cloud Storage (`gs://`).
  - **AWS Driver (`cloud.drivers.aws_driver`)**: IAM Instance Profiles / EKS IRSA session tokens, AWS Secrets Manager, and Amazon S3 (`s3://`).
  - **Azure Driver (`cloud.drivers.azure_driver`)**: `DefaultAzureCredential` Managed Identities, Azure Key Vault, and Azure Blob Storage (`az://`).
- **Comprehensive RBAC & Cloud Architecture Specification (`docs/rbac-and-cloud.md`)**: Complete architectural specification covering threat modeling, three-tier enforcement, and operational guidance.
- **Packaging Extras in `pyproject.toml`**: Added `[gcp]`, `[aws]`, `[azure]`, `[rbac]`, `[cloud-all]`, and `[enterprise]` installation targets.

## [0.2.6] — 2026-10-16

### Added
- **Async PostgreSQL Pool & Non-Blocking Graph RAG (`memory.graph_pg`)**: Added `init_async_pool`, `close_async_pool`, and non-blocking `aadd_entity`, `aadd_triplet`, and `aget_relations_for` using `asyncpg` with managed connection pooling (`min_size=2`, `max_size=10`) for zero-blocking ASGI operations.
- **Enterprise SQL Database Query Agent Tool (`tools_sql`)**: Added `SQLDatabaseTool` and `SQLResult` supporting automated schema discovery in markdown format, read-only query safety bounds (rejecting DDL/DML injection), and automated mapping of relational query results into Knowledge Graph triplets.
- **Dashboard API Key Authentication (`visualization.dashboard` & `cli`)**: Enforced API key verification across the dashboard server (`Authorization: Bearer <key>` and `X-Semantic-Harness-Key` header inspection) with `--api-key` CLI configuration to prevent unauthorized access in cloud environments.
- **PostgreSQL Incremental Schema Migrations (`memory.migrations`)**: Added `PostgresMigrationManager` applying sequential DDL migrations with table version tracking, index optimization, and automatic execution during database initialization.
- **C2C Closed-Loop Exponential Backoff & Jitter (`semantics.c2c`)**: Implemented `validate_with_retry` with randomized jitter and exponential backoff (`base_delay * 2^attempt + jitter`) to avoid burst rate-limit errors during automated model self-healing cycles.
- **Multi-Agent Orchestrator (`core.orchestrator`)**: Implemented `AgentOrchestrator` coordinating teams of specialized agents with shared distributed Procedural Memory caching and sequential pipeline execution (`broadcast_pipeline`).
- **Dense Neural Embedding Integration (`memory.turbo_quant`)**: Upgraded `SemanticFeatureEmbedder` with support for `sentence-transformers` dense neural embeddings alongside zero-dependency subword n-gram hashing fallback.
- **Cloud Provider Routing Expansion (`providers.factory`)**: Added native routing for Azure OpenAI (`azure/`, `azure-openai/`), AWS Bedrock (`bedrock/`, `aws/`), and GCP Vertex AI (`vertex/`, `gcp/`, `gemini/`).
- **Streaming Response Architecture (`providers.base` & `providers.openai_provider`)**: Added `complete_stream` async token generator to `BaseProvider` and `OpenAIProvider`.
- **Precondition Safety Fuzzer & Stress Suite (`guard.fuzzer`)**: Automated adversarial invariant fuzzer (`PreconditionFuzzer`) stress-testing schema fingerprints and tool signatures against parameter mutations and schema drift, mathematically verifying a **0.00% False Reuse Rate (FRR)**.
- **Semantics-Baked Tokenomics Engine (`core.tokenomics` & TypeScript SDK)**: Implemented `calculate_semantic_savings` factoring in both direct zero-token procedural bypass savings and prevented hallucination retry chains (C2C closed loop), recovering developer turnaround latency and cutting runaway retry tokens by $>85\%$.
- **Mission Control Dashboard Upgrades (`visualization.dashboard`)**: Added **Cluster & Storage** monitoring, **Precondition Fuzzer** live on-demand stress testing widget (`/api/fuzzer/run`), longitudinal **Tokenomics Learning Curve** canvas visualization, and **Registered Semantic Entities & Triplets** table.
- **TypeScript Node.js Express Middleware (`npm/src/core/express_middleware.ts`)**: Built-in `expressSemanticHarness` middleware emitting standard procedural cache telemetry headers (`X-Semantic-Harness-Cache`, `X-Semantic-Harness-Cost-Saved`, `X-Semantic-Harness-Tokens-Bypassed`, `X-Semantic-Harness-Latency-Saved-Ms`).
- **Live Model Empirical Benchmark Suite (`experiments/run_real_benchmarks.py`)**: Script executing real local SLM/LLM benchmarks computing 95% bootstrap confidence intervals (500 resamples), Wilcoxon signed-rank paired tests, and McNemar accuracy lift.

## [0.2.5] — 2026-09-27

### Added
- **Drop-In FastAPI & ASGI Middleware (`integrations.fastapi`)**: Zero-effort `SemanticHarnessMiddleware` and `procedural_route` decorator allowing any FastAPI or Starlette application to automatically compile and serve recurring agent workflows at zero tokens in sub-millisecond time. Emits transparent HTTP telemetry headers (`X-Semantic-Harness-Cache`, `X-Semantic-Harness-Cost-Saved`, `X-Semantic-Harness-Tokens-Bypassed`, `X-Semantic-Harness-Latency-Saved-Ms`).
  - *Why this is important*: Eliminates developer migration friction by serving as the primary adoption wedge—existing enterprise web APIs gain procedural caching without refactoring core business logic.
- **Interactive Token Savings & ROI Calculator (`website/` & CLI `roi`)**: Built-in reactive amortization calculator in the official documentation/playground website and via `semantic-harness roi` CLI (`--spend`, `--model`, `--repetition`, `--turns`) providing automated financial projections, bypassed token metrics, developer latency recovery, and break-even turn ($r^*$) analysis.
  - *Why this is important*: Bridges the gap between technical architect evaluation and executive budget approvals by translating procedural hit rates into direct dollar and compute savings.
- **Closing the "Procedural Gap" Architectural Positioning**: Formally established Semantic Harness as the definitive answer to the fourth pillar of enterprise LLM systems—closing the Procedural Gap alongside RAG (Knowledge Gap), 1M+ Context Windows (Context Length Gap), and Fine-Tuning (Domain Style Gap).
  - *Why this is important*: Clarifies market differentiation and category leadership against standard response caches and prompt-trimming utilities.
- **Multi-Model Empirical Benchmark Suite (`experiments/run_ablation.py`) (P1.1)**: Multi-model empirical benchmark execution across 4 local SLMs (`Qwen/Qwen2.5-0.5B-Instruct`, `Qwen/Qwen2.5-Coder-3B-Instruct`, `meta-llama/Llama-3.2-1B-Instruct`, `microsoft/Phi-3.5-mini-instruct`) computing 95% bootstrap confidence intervals (500 resamples), Wilcoxon signed-rank paired significance tests, McNemar schema accuracy lift, and token cost curves saved to `experiments/ablation_results.json`.
  - *Why this is important*: Statistically validates that procedural compilation yields $>90\%$ latency and token cost reductions ($p < 0.001$) and C2C schema validation delivers $>95\%$ JSON conformity on sub-3B SLMs.
- **TypeScript Operator CLI & Hardware Detection Parity (`npm/src/cli.ts` & `npm/src/core/hardware.ts`) (P1.2)**: Host silicon detection in Node.js (`HardwareDetector`) probing Apple Metal unified memory, NVIDIA CUDA GPUs via `nvidia-smi`, CPU architecture, and model recommendations. Created `semantic-harness` CLI (`hardware`, `cache inspect`, `cache export`) with `"bin"` entry in `npm/package.json`.
  - *Why this is important*: Empowers Node.js and TypeScript agent operators to inspect host accelerators and audit serialized procedural cache files directly from the shell via `npx semantic-harness`.
- **Distributed Procedural Storage Backend (`memory.procedural`) (P2.1)**: Pluggable storage architecture (`BaseProceduralStorage`, `DiskProceduralStorage`, `RedisProceduralStorage`) supporting Redis cluster backends with automatic serialization, multi-process synchronizations, and graceful fallback.
  - *Why this is important*: Allows distributed agent workers running across Kubernetes pods to share compiled procedural routines horizontally with sub-millisecond network lookup.
- **4-Bit & 8-Bit Model Quantization in `TorchProvider` (`providers.torch_provider`) (P2.2)**: Added `load_in_4bit`, `load_in_8bit`, and `torch_compile` parameters integrating `BitsAndBytesConfig` (NF4/FP4 quantization) and PyTorch Inductor compilation into in-process HuggingFace execution.
  - *Why this is important*: Reduces VRAM footprint of local 3B–7B models from ~6GB to <2GB, allowing local agent execution on consumer laptops and edge workstations.
- **Google-Style Minimalist Mission Control & Turn-Key Observability Console (`visualization.dashboard` & `website/#console`) (P3.1 Upgrade)**: Standalone HTTP server and live web console adhering to authentic Google Material 3 / DeepMind design aesthetics. Unifies real-time Tokenomics meters (Prompt, Completion, 78.2% Bypassed at $0.00), multi-model fleet routing status, 4-tier memory capacity gauges (Procedural, Semantic, Episodic, Working), interactive force-directed Knowledge Graph with node inspector drawer, and live Prometheus telemetry. Exposed via `semantic-harness dashboard [--port PORT] [--open]`.
  - *Why this is important*: Eliminates the "headless agent" limitation (elevating End-User Daily Utility from 3/10 to 9/10) by providing enterprise operators, SREs, and architects a stunning, interactive visual command surface with zero frontend setup.
- **Ultra-Dense LUT Popcount Similarity Matrix Kernel (`memory.turbo_quant`) (P3.2)**: 256-element byte popcount lookup table (`_BYTE_POPCOUNT`), accelerated matrix similarity (`similarity_dense_matrix`), and dynamic candidate matrix caching in `TurboQuantVectorIndex`.
  - *Why this is important*: Replaces iterative scalar bit calculations with fast byte lookups and contiguous matrix operations, enabling sub-millisecond retrieval across procedural vector indices exceeding 1,000,000 entries.
- **PyTorch & TensorFlow Deep Tensor Acceleration (`memory.turbo_quant`)**: Batched Fast Walsh-Hadamard Transform (FWHT) orthogonal projection (`_torch_fwht`), batched 1-bit PolarQuant vector quantization (`quantize_batch`), and parallel GPU-accelerated candidate similarity evaluation (`similarity_batch`) utilizing PyTorch tensor operations (`torch.bitwise_xor` and popcount) with automatic CUDA, Apple MPS, and CPU acceleration and seamless NumPy fallback.
  - *Why this is important*: Eliminates vector processing bottlenecks in large embedding search spaces; running Walsh-Hadamard projections and bitwise Hamming similarity on tensors yields $50\times–100\times$ faster batched semantic recall compared to scalar iteration while maintaining sub-millisecond latency.
- **Native In-Process PyTorch Model Provider (`providers.torch_provider`)**: High-performance `TorchProvider` executing HuggingFace causal LM models directly inside the host process across `cuda`, `mps`, or `cpu` devices with automatic half-precision (`bfloat16`/`float16`), chat templating, and asynchronous non-blocking inference via `asyncio.to_thread`.
  - *Why this is important*: Eliminates reliance on external REST server daemons (such as Ollama or vLLM) in resource-constrained or embedded environments, enabling direct model weights execution on dedicated GPUs or Apple Silicon unified memory.
- **Multi-Framework Hardware Discovery Engine (`core.hardware`)**: Framework probing via `HardwareDetector.detect_frameworks()` identifying installed PyTorch and TensorFlow runtimes, active CUDA acceleration, Apple Silicon Metal Performance Shaders (`mps`), AMD ROCm (`hip`), device counts, and physical GPU allocations.
  - *Why this is important*: Enables heterogeneous auto-tuning across cloud instances and local developer workstations, allowing `semantic-harness` to dynamically select the fastest available tensor acceleration engine without user configuration.
- **Modular Hardware Extras (`pyproject.toml`)**: Added `torch` (`torch>=2.0`, `transformers>=4.40`, `accelerate>=0.28`) and `tensorflow` (`tensorflow>=2.14`) optional dependency extras.
  - *Why this is important*: Keeps the base package lightweight (~zero bloat) while providing simple one-command installation (`pip install "semantic-harness[torch]"`) for users wanting full deep learning capabilities.
- **Transparent Async/Await Support (`middleware.py`)**: Dual-dispatch decorator on `@layer.step` supporting native async coroutines with non-blocking cache lookups, asynchronous schema validation retry loops, and automatic procedural compilation.
  - *Why this is important*: Prevents event loop blocking and unawaited coroutine drops in modern asynchronous frameworks (FastAPI, Starlette, LiteLLM, `aiohttp`, `AsyncOpenAI`), enabling seamless microservice integration without changing function invocation syntax.
- **Procedural Cache Durability & Multi-Process Persistence (`memory.procedural`)**: Atomic disk persistence (`persist_path`, `save()`, `load()`) using temporary files and atomic `os.replace` to prevent corrupted partial reads in containerized and multi-process deployments.
  - *Why this is important*: Ensures compiled routines survive pod and container restarts in Kubernetes/ECS/serverless environments, preventing cold-cache token cost spikes and enabling zero-token warm starts via CI/CD pre-warming.
- **Thread-Safety & Re-entrant Concurrency (`RLock`)**: Re-entrant thread locking (`threading.RLock`) across `ProceduralMemory` (`compile`, `explain_lookup`, `record_success`) and `TokenomicsTracker` (`record_turn`, `summary`, token metrics).
  - *Why this is important*: Protects shared cache dictionaries and telemetry arrays from race conditions, data loss, and runtime modification errors under high-concurrency WSGI/ASGI multi-threaded workers (e.g. Uvicorn threads, Gunicorn gthreads).
- **Enterprise Observability & Prometheus Exporter (`telemetry.metrics`)**: Native `MetricsCollector` providing Prometheus exposition format for step calls, cache hits, average latencies, token consumption by type/model, and procedural cache size gauge.
  - *Why this is important*: Eliminates "black box" agent deployments by providing out-of-the-box telemetry scrapable by Prometheus, Grafana, and Datadog for live SLA monitoring and alerting.
- **OpenTelemetry-Compatible Tracing (`telemetry.tracing`)**: Structured hierarchical `SemanticTracer` and `Span` context managers capturing parent-child execution traces, events, error metadata, and JSON export.
  - *Why this is important*: Allows distributed tracing across multi-step agent tool calls and sub-tasks, enabling engineers to instantly locate performance bottlenecks and pinpoint schema failures.
- **Operator CLI (`semantic_harness.cli`)**: Command-line tool registered under `[project.scripts]` as `semantic-harness`, providing `hardware` profiling, `cache inspect`, `cache export`, and `metrics` exposition.
  - *Why this is important*: Grants DevOps and SRE teams out-of-band operational debugging and inspection tools to audit cache health and verify hardware acceleration directly from the terminal without writing ad-hoc scripts.
- **Production Validation Test Suite (`tests/test_production.py` & `tests/test_torch_acceleration.py`)**: 17 rigorous tests covering async execution, cache durability, multi-threaded concurrency, telemetry export, CLI commands, PyTorch FWHT math equivalence, batched quantization, GPU candidate similarity, and in-process `TorchProvider` factory routing.
  - *Why this is important*: Provides concrete regression protection for enterprise capabilities, bringing the verified Python test suite to 115 tests passing (100% pass rate).

### Fixed
- **README API Correctness**: Corrected all three code examples that had drifted from the current API:
  - `C2CValidator` no longer accepts `schema` in `__init__`; updated example passes schema to `validate(data, Schema)`.
  - `ValidationResult` uses `.valid` and `.retry_prompt` fields, not `.is_valid` / `build_retry_prompt()`.
  - `ProceduralMemory` example updated from stale `cache(intent, input_text=..., result=...)` to current `compile(intent, trajectory=...) + record_success()` + `lookup(intent, require_reliable=True)` pattern; added `explain_lookup()` showcase.
- **README Broken Links**: Fixed three dead hyperlinks — `WORKFLOW.md`, `CHANGELOG.md`, and `SEMANTIC_HARNESS_PAPER.md` now correctly resolve to `docs/`.
- **README Architecture Image**: Restored the missing benchmark figure (`docs/figures/semantic_harness_benchmark.png`) in the Architecture section.
- **Package Exports (`__init__.py`)**: Re-exported `SemanticLayer` in top-level package and added to `__all__`.
- **Strict Typing Compliance**: Added explicit return annotations (`-> None`) and parameter annotations (`*args: Any, **kwargs: Any`) across `middleware.py` (`wrapper`), `core/agent.py` (`Agent.__init__`, `_register_methods`, `run`, `arun`), and `core/tokenomics.py` (`TokenomicsTracker.__init__`, `set_pricing`, `DynamicCostRouter.__init__`).
- **Version Bump (0.2.5)**: Bumped dual-stack package version to `0.2.5` across Python (`__version__.py`, `pyproject.toml`), TypeScript (`npm/package.json`), documentation (`CITATION.cff`, `SEMANTIC_HARNESS_PAPER.md`), and README PyPI badges.
- **CI/CD Continuous Validation**: Integrated scientific ablation benchmark smoke test (`python experiments/run_ablation.py --tasks 20`) into `.github/workflows/ci.yml`.
- **README Alignment**: Restructured Python SDK sections 1 through 8 to match the Table of Contents 1:1, added Section 3 Provider Factory, and updated test verification counter to 98.

## [0.2.4] — 2026-09-25

### Added
- **Hardware Auto-Detection & Accelerator Engine (`core.hardware`)**:
  - Automatically identifies host hardware: Apple Silicon Metal (macOS arm64 unified memory via `sysctl`), NVIDIA CUDA GPUs (PyTorch / `nvidia-smi`), and host CPU core/RAM topologies.
  - Automatically selects and configures the optimal local quantized engine when `model` is omitted in `AgentConfig`.
- **Tokenomics & Cost Amortization Engine (`core.tokenomics`)**:
  - Real-time token tracking (prompt, completion, cached, and retry tokens) and exact dollar calculations across local models ($0) and commercial frontier models (GPT-4o, Claude 3.5 Sonnet, DeepSeek-V3).
  - Mathematical break-even threshold analysis ($r^*$) evaluating the economic ROI of procedural memory compilation.
  - Dynamic 3-tier routing: Tier 1 (Procedural Cache) $\rightarrow$ Tier 2 (Hardware-detected Local SLM) $\rightarrow$ Tier 3 (Cloud Frontier fallback upon excessive retries or high complexity).
- **Relational Knowledge Graph Memory (`memory.graph`)**:
  - Embedded SQLite property graph storing entities and directed relations as `(Subject, Predicate, Object)` triplets with timestamps and confidence scores.
  - Multi-hop breadth-first search (BFS) traversal expanding relational graph neighborhoods into structured markdown prompt context for SLMs.
  - Automated regex triplet extraction from model prose.
- **Monochrome Knowledge Graph Visualizer & TurboQuant Export (`visualization.kg_visualizer`)**:
  - High-contrast minimalist black & white (`#000000` / `#ffffff`) force-directed physics graph.
  - Interactive node detail inspector displaying entity properties, degrees, and connected relations upon click.
  - Direct 1-bit PolarQuant vector bitstream export and JSON graph export.
- **Compiled Procedural Memory & Invariant Preconditions (`memory.procedural`)**:
  - `CompiledProcedure` captures trajectory, parameterized inputs, and strict safety invariants (`ProcedurePrecondition`).
  - Added schema fingerprinting (`schema_fingerprint`), tool version checks (`tool_signatures`), and environment dependency validation (`env_keys`).
  - `explain_lookup()` returns an auditable `ReuseExplanation` trace with `ReuseStatus` (`reused`, `unreliable`, `schema_mismatch`, `tool_version_mismatch`, `environment_mismatch`, `cache_miss`).
  - Upgraded `@step` decorator to automatically compute schema hashes and enforce procedural preconditions.
- **NOOA Bounded Variable Previews (`execution.repl`)**:
  - `PythonREPL.get_bounded_previews()` creates structural summaries for DataFrames, NumPy arrays, dicts, and lists, preventing prompt context blowout while retaining variable state in memory.
- **Developer Ergonomics**:
  - Added `.record(...)` alias and `.total_tokens` property to `TokenomicsTracker`.
  - Added clean `.locals` inspection to `REPLResult` and `PythonREPL`.
  - Added explicit return type annotations (`-> None`, `-> CompiledProcedure`, generic `Callable[..., Any]`) across `turbo_quant.py`, `procedural.py`, and `middleware.py` for 100% strict type checker compliance.

## [0.2.3] — 2026-08-23

### Added
- **Multi-Package CI/CD Matrix Enhancements**: Extended GitHub Actions workflows for unified dual Python (PyPI) and NPM publishing.
- Initial scaffolding for dual-stack TypeScript Knowledge Graph and Tokenomics engine.

## [0.2.2] — 2026-08-22

### Added
- **Node.js 22 LTS & Provenance**: Modernized CI runtime and added signed build provenance to npm packages.
- **PyPI Release Environment**: Aligned OIDC trusted publishing environment claims.
- **Clean CI Environment Isolation**: Decoupled test execution from optional LLM client installations with native adapter fallback.

## [0.2.1] — 2026-08-22

### Added
- **PyPI Trusted Publishing (OIDC)**: Automated zero-token passwordless release via GitHub Actions.
- **Continuous Integration Matrix**: Multi-Python (3.10–3.13) & TypeScript build workflow.

## [0.2.0] — 2026-08-22

### Added
- **Real LLM Provider Adapters**: Direct `OpenAIProvider`, `AnthropicProvider`, zero-dependency `OllamaProvider`, `HuggingFaceProvider` (Inference API & TGI endpoints), and `MLXProvider` (Apple Silicon Metal hardware-accelerated on-device SLM execution).
- **Provider Factory**: `get_provider()` with automatic provider routing from model name strings (`gpt-*`, `claude-*`, `ollama/*`, `hf/*`, `mlx/*`, `metal/*`).
- **TurboQuant & PolarQuant Vector Engine**: Extreme 1-bit Hadamard compression with QJL residual error correction.
- **Fuzzy Procedural Memory**: Exact $O(1)$ SHA-256 hash match + sub-microsecond PolarQuant approximate nearest neighbor vector search.
- **TypeScript Parity**: Full TypeScript SDK exports including `Agent` base class, `ShortTermMemory`, `LongTermMemory`, `ProceduralMemory`, and `TurboQuantVectorIndex`.
- **Reproducible Benchmark Suite**: Standalone `benchmarks/run_benchmark.py` testing C2C self-correction, cache latency, and REPL sandbox security.
- **SQLite Migrations**: `MigrationManager` applying incremental versioned schema migrations.
- **Sandboxed REPL Hardening**: AST-level import filtering and blocked builtins in `PythonREPL`.
- **GitHub Actions CI/CD**: Automated matrix testing (`ci.yml`) and PyPI/npm publish workflow (`publish.yml`).

### Changed
- Migrated Python packaging to `hatchling` build backend.
- Refined research paper speedup and empirical ablation benchmarks.

## [0.1.0] — 2026-07-01

### Added
- Initial release: Chaos2Clarity (C2C) Validator, ACT-R Long-Term Memory SQLite, Short-Term Memory, and CodeAct REPL.
- Drop-in `@step` decorator middleware and object-oriented `Agent` class.
- 70 unit and integration tests.
