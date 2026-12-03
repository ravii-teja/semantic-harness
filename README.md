
<img width="1983" height="793" alt="semantic-harness" src="https://github.com/user-attachments/assets/6bc59635-661f-4793-adf3-bdc5151a2cce" />



# ⚡ Semantic Harness

[![CI](https://github.com/ravii-teja/semantic-harness/actions/workflows/ci.yml/badge.svg)](https://github.com/ravii-teja/semantic-harness/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/semantic-harness.svg?color=blue)](https://pypi.org/project/semantic-harness/)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.19414309.svg)](https://zenodo.org/records/19414309)
[![PyPI Downloads](https://img.shields.io/pypi/dm/semantic-harness.svg)](https://pypi.org/project/semantic-harness/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)]()
[![Tests](https://img.shields.io/badge/tests-222%20passed-brightgreen.svg)]()
[![MCP](https://img.shields.io/badge/MCP-2026--07--28-blue.svg)]()
[![OpenTelemetry](https://img.shields.io/badge/OTel-GenAI%20Conventions-blueviolet.svg)]()
[![TypeScript](https://img.shields.io/badge/typescript-5.0+-3178C6.svg)]()
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

> **Semantic middleware and runtime harness for autonomous AI agents.**  
> Validate outputs, eliminate redundant LLM reasoning with procedural caching, manage 3-tier memory hierarchies, and execute CodeAct REPL loops across small (<0.5GB to 3B) and frontier models.  
> **Author:** [Bankupalli Ravi Teja](https://www.linkedin.com/in/raviiteja/) | **Research:** [Chaos to Clarity (Zenodo: 19414309)](https://zenodo.org/records/19414309)

---

## 📑 Table of Contents

- [Overview](#-overview)
- [📦 Installation & Verification](#-installation--quick-verification)
- [Closing the "Procedural Gap"](#-closing-the-procedural-gap)
- [Master Architecture Specification (docs/architecture.md)](./docs/architecture.md)
- [System Context & Implementation Reference (docs/context.md)](./docs/context.md)
- [Enterprise Workflow & Adoption Guide (WORKFLOW.md)](./docs/WORKFLOW.md)
- [Why Semantic Harness?](#-why-semantic-harness)
- [Architecture](#-architecture)
- [Monorepo Structure](#-monorepo-structure)
- [Python SDK: How to Use](#-python-sdk)
  - [1. Drop-in `@step` Decorator Middleware](#1-drop-in-step-decorator)
  - [2. Drop-in FastAPI & ASGI Middleware](#2-drop-in-fastapi--asgi-middleware)
  - [3. Object-Oriented Agent with Memory Tiers](#3-object-oriented-agent-harness)
  - [4. Auto-Routing Provider Factory](#4-provider-factory-openai-anthropic-ollama-hf-mlx-pytorch)
  - [5. Chaos2Clarity (C2C) Self-Correction](#5-chaos2clarity-c2c-self-correction)
  - [6. TurboQuant Procedural Memory Caching](#6-turboquant-procedural-memory-caching)
  - [7. CodeAct Sandboxed REPL & Bounded Previews](#7-codeact-sandboxed-repl-execution)
  - [8. Tokenomics & Cost Amortization Engine](#8-tokenomics--cost-amortization-engine)
  - [9. Relational Knowledge Graph (KG) Memory](#9-relational-knowledge-graph-kg-memory)
  - [10. CLI Operator Tooling, Mission Control & ROI Calculator](#10-cli-operator-tooling-mission-control--roi-calculator)
- [TypeScript / Node SDK](#-typescript--node-sdk)
- [Verification & Benchmarks](#-verification--benchmarks)
- [Research Foundations](#-research-foundations)
- [Changelog (CHANGELOG.md)](./docs/CHANGELOG.md)
- [License](#-license)

---

## 📦 Installation & Quick Verification

### 1. Install via pip

Install the package directly from [**PyPI**](https://pypi.org/project/semantic-harness/):

```bash
pip install semantic-harness
```

Or install with specific extras (`[mcp]`, `[otel]`, `[proxy]`, `[enterprise]`):
```bash
# OpenAI / Anthropic / MCP / OpenTelemetry / Proxy
pip install "semantic-harness[openai,mcp,otel,proxy]"

# Anthropic Claude
pip install "semantic-harness[anthropic]"

# Hugging Face Inference API / TGI
pip install "semantic-harness[huggingface]"

# Apple Silicon Metal hardware acceleration (Mac M1/M2/M3/M4 via MLX)
pip install "semantic-harness[mlx]"

# Deep Tensor Acceleration & In-Process Model Execution (PyTorch / CUDA / Apple MPS)
pip install "semantic-harness[torch]"

# TensorFlow Pipeline Integration
pip install "semantic-harness[tensorflow]"

# All providers & acceleration engines
pip install "semantic-harness[all]"
```

### 2. Verify Post-Installation

Run this one-liner in your terminal to verify installation:

```bash
python -c "import semantic_harness; print(f'⚡ Semantic Harness v{semantic_harness.__version__} is ready!')"
```

---

## 💡 Quickstart: How to Use Post-Installation

### Minimal 3-Line Middleware Example

```python
from pydantic import BaseModel
from semantic_harness import step

class SentimentResult(BaseModel):
    sentiment: str  # "positive" | "negative" | "neutral"
    confidence: float

# Wrap ANY existing function with @step for schema validation & zero-token caching
@step(validates=SentimentResult, cache=True)
def analyze_review(text: str) -> dict:
    # Your LLM call (OpenAI, Anthropic, Ollama, HuggingFace, MLX, etc.)
    return {"sentiment": "positive", "confidence": 0.98}

# Turn 1: Validated against SentimentResult schema
res1 = analyze_review("Fast delivery and amazing customer support!")

# Turn 2: Exact same intent? Procedural cache serves result in 0.60 µs with 0 tokens!
res2 = analyze_review("Fast delivery and amazing customer support!")
```

### 1-Line Drop-In SDK Wrapper, Proxy & MCP Server (`v0.5.0`)

```python
from openai import OpenAI
from semantic_harness import wrap

# Wrap OpenAI / Anthropic clients directly for 0-token procedural reuse + C2C healing
client = wrap(OpenAI())
```

```bash
# 1. Verify environment readiness, hardware, sandbox & integrations
semantic-harness doctor

# 2. Estimate ROI directly on your existing JSONL agent logs
semantic-harness replay ./session.jsonl --model gpt-4o

# 3. Start an OpenAI-compatible HTTP caching proxy (OPENAI_BASE_URL=http://localhost:8787/v1)
semantic-harness proxy --port 8787

# 4. Serve compiled procedures as MCP tools (stdio or Streamable HTTP)
semantic-harness mcp serve --transport stdio
```

---

## 🎯 Closing the "Procedural Gap"

The AI industry has solved three critical bottlenecks over the past three years:
1. **Knowledge Gap** &rarr; Solved by **RAG** (retrieval-augmented generation over external vector DBs).
2. **Context Window Gap** &rarr; Solved by **1M+ Token Windows** (ingesting massive prompts without overflow).
3. **Domain Style Gap** &rarr; Solved by **Fine-Tuning & LoRA** (adapting internal neural weights for syntax and tone).

```
┌────────────────────────────────────────────────────────────────────────┐
│               THE 4TH PILLAR OF PRODUCTION AI SYSTEMS                  │
├───────────────────┬─────────────────────────┬──────────────────────────┤
│ Architectural Gap │ Solved By               │ Operational Impact       │
├───────────────────┼─────────────────────────┼──────────────────────────┤
│ 1. Knowledge Gap  │ RAG & Vector DBs        │ External factual context │
│ 2. Context Gap    │ 1M+ Token Windows       │ Ingestion without drop   │
│ 3. Domain Tone    │ Fine-Tuning & LoRA      │ Stylistic specialization │
│ 4. Procedural Gap │ SEMANTIC HARNESS        │ $0-Token / <1µs Routines │
└───────────────────┴─────────────────────────┴──────────────────────────┘
```

Until now, **nobody has solved the Procedural Gap**: why production agents re-reason through deterministic, repetitive workflows every single turn. **Semantic Harness is the architectural answer.** It compiles multi-turn model reasoning into verified, parameterized Python AST procedures, bypassing the model entirely on warm paths.

---

## 🚀 Why Semantic Harness?

| Problem | Without Semantic Harness | With Semantic Harness |
|---|---|---|
| **Small Model Failures** | Malformed JSON crashes the agent pipeline. | C2C validator feeds targeted schema diffs back to LLM for instant self-healing. |
| **Redundant API Costs** | Identical tasks re-query expensive LLMs every time. | Procedural cache serves verified workflows in ~1 µs with 0 tokens. |
| **Context Window Exhaustion** | Long agent conversations overflow model context. | Token budget engine trims context dynamically while preserving vital history. |
| **Volatile Agent Knowledge** | Agent forgets facts across session boundaries. | ACT-R ranked SQLite long-term memory surfaces relevant facts spontaneously. |

---

## 🏛️ Architecture

![Semantic Harness — Cognitive Middleware & Procedural Architecture](./docs/figures/semantic-harness.png)

---

## 📂 Monorepo Structure

```
semantic-harness/
├── check.sh                  # One-command system check (Python + Examples)
├── install.sh                # Environment installer
├── python/                   # Python Core Implementation (v0.5.0)
│   ├── pyproject.toml        # Hatch / pip configuration (with py.typed)
│   ├── README.md             # Python-specific documentation
│   ├── semantic_harness/     # Core package
│   │   ├── adapters/         # LangGraph interceptor, MCP stdio/HTTP server & guard proxy
│   │   ├── cloud/            # Multi-cloud drivers (GCP, AWS, Azure, Local)
│   │   ├── compiler/         # TrajectoryCompiler (ProcedureIR) & NL SlotExtractor
│   │   ├── core/             # Agent, Loop, ShadowVerification, Lifecycle, IR, Orchestrator
│   │   ├── execution/        # IsolatedExecutor (rlimit/network block), CodeAct, PythonREPL
│   │   ├── guard/            # PreconditionFuzzer & loop guards
│   │   ├── integrations/     # wrap(OpenAI/Anthropic), LiteLLM callback, HTTP Proxy, FastAPI
│   │   ├── memory/           # STM, LTM (ACT-R), ProceduralMemory, PolarQuant, Postgres KG
│   │   ├── providers/        # OpenAI, Anthropic, Ollama, HF, MLX, PyTorch
│   │   ├── security/         # RBAC, OIDC/JWKS, Cedar/OPA/Local policy engines
│   │   ├── semantics/        # C2C validator, JSON extraction, context budget
│   │   ├── telemetry/        # OpenTelemetry SDK bridge (GenAI conventions) & Prometheus
│   │   ├── visualization/    # Mission Control Dashboard (CRUD + Graph + Fuzzer)
│   │   └── middleware.py     # @step decorator & trace context
│   ├── examples/             # Runnable quickstart scripts
│   └── tests/                # 222+ unit and integration tests
└── npm/                      # TypeScript / Node.js Implementation (v0.5.0)
    ├── package.json          # NPM package config
    ├── tsconfig.json         # TypeScript configuration
    └── src/                  # TypeScript implementation
        ├── adapters/         # Vercel AI SDK middleware, MCPAdapter & MCPProxy
        ├── compiler/         # TrajectoryCompiler & SlotExtractor
        ├── core/             # Agent, ProcedureIR, Express middleware, Tokenomics, Hardware
        ├── executor/         # REPL Executor
        ├── memory/           # Memory tiers & PolarQuant
        ├── semantics/        # Zod C2C validation
        └── strategies/       # CodeAct & Predict strategies
```

---

## 🐍 Python SDK

### Installation

```bash
cd semantic-harness/python
pip install -e .
```

Or with all optional dependencies:
```bash
pip install -e ".[all]"
```

### 1. Drop-in `@step` Decorator

Wrap any function with `@step` to add schema validation and procedural caching without rewriting your logic:

```python
from pydantic import BaseModel
from semantic_harness import step

class CodeReview(BaseModel):
    summary: str
    issues_found: int
    approved: bool

@step(validates=CodeReview, cache=True)
def review_code(diff: str) -> dict:
    # Your LLM call (OpenAI, Anthropic, Ollama, etc.)
    return llm_client.generate_json(diff)

# 1. Automatically validates against CodeReview schema
# 2. Automatically learns and caches successful workflow
# 3. Repeated diffs bypass LLM completely!
result = review_code(diff="git diff...")
```

### 2. Drop-in FastAPI & ASGI Middleware

Add zero-effort procedural compilation and token caching to any FastAPI or Starlette application in 3 lines:

```python
from fastapi import FastAPI
from pydantic import BaseModel
from semantic_harness.integrations.fastapi import (
    SemanticHarnessMiddleware,
    procedural_route,
)

app = FastAPI(title="Enterprise Agent API")

# 1. Mount middleware to auto-intercept and cache agent endpoints
app.add_middleware(
    SemanticHarnessMiddleware,
    cache_paths=["/api/v1/agent", "/api/v1/generate"],
    pricing_model="gpt-4o",
)

class QueryOutput(BaseModel):
    summary: str
    action_items: list[str]

# 2. Or decorate specific routes with verified procedural compilation
@app.post("/api/v1/agent")
@procedural_route(validates=QueryOutput, cache=True)
async def run_agent(req: dict):
    # Executes once via LLM; repeat calls execute in <1ms at $0.00!
    # Returns X-Semantic-Harness-Cache: HIT and X-Semantic-Harness-Cost-Saved headers
    return await my_agent.run(req["query"])
```

### 3. Object-Oriented Agent Harness

```python
from semantic_harness import Agent, AgentConfig
from pydantic import BaseModel

class ResearchAgent(Agent):
    """You are a research analyst summarizing corporate disclosures."""

    def extract_financials(self, company: str) -> dict:
        """Extract revenue and net income."""
        ...

agent = ResearchAgent(config=AgentConfig(model="gpt-4o-mini"))

# Store memory with ACT-R importance ranking
agent.long_term.remember("nvidia_q4", "NVIDIA Q4 revenue reached $39.3B", importance=0.95)

# Spontaneous recall injects memories during execution
response = agent.run("Summarize NVIDIA's latest quarterly performance.")
print(response)
```

### 4. Provider Factory (OpenAI, Anthropic, Ollama, HuggingFace, MLX, PyTorch)

```python
from semantic_harness import get_provider

# Automatically selects and routes by model prefix:
provider = get_provider("ollama/qwen2.5-coder:3b")  # Local zero-cost SLM
# Or "gpt-4o", "claude-3-5-sonnet", "hf/meta-llama/...", "mlx/qwen2.5-7b"
# Or run direct in-process PyTorch on CUDA / Apple MPS:
# provider = get_provider("torch/Qwen/Qwen2.5-Coder-3B-Instruct")
response = provider.complete("Write a python quicksort function.")
print(response.content)
```

### 5. Chaos2Clarity (C2C) Self-Correction

```python
from semantic_harness.semantics import C2CValidator
from pydantic import BaseModel

class UserProfile(BaseModel):
    user_id: int
    username: str
    email: str

# C2CValidator takes no schema in __init__ — schema is passed at validate() time
validator = C2CValidator()

# When an LLM produces malformed data:
raw_output = {"user_id": "not_an_int", "username": "alice"}
result = validator.validate(raw_output, UserProfile)

if not result.valid:
    # Generates precise, actionable correction prompt for LLM retry
    print(result.retry_prompt)
```

### 6. TurboQuant Procedural Memory Caching

```python
from semantic_harness.memory import ProceduralMemory

proc_mem = ProceduralMemory()

# Compile a verified workflow trajectory into procedural memory
proc_mem.compile(
    intent="invoice_extraction",
    trajectory={"invoice_no": "INV-2026-99", "total": 1250.0, "currency": "USD"},
    confidence=1.0,
)
proc_mem.record_success("invoice_extraction")
proc_mem.record_success("invoice_extraction")
proc_mem.record_success("invoice_extraction")  # meets min_success_count=3

# Subsequent exact or semantic match:
hit = proc_mem.lookup("invoice_extraction", require_reliable=True)
if hit:
    print("Served from cache in 1.25 µs (100% token savings):", hit.procedure)

# Or use explain_lookup() for a full audit trace:
result, explanation = proc_mem.explain_lookup(
    intent="invoice_extraction",
    require_reliable=True,
)
print(explanation.status)   # ReuseStatus.REUSED
print(explanation.reasons)  # ["Exact or semantic intent match", ...]
```

### 7. CodeAct Python REPL Execution & Bounded Previews

```python
from semantic_harness.execution import PythonREPL

repl = PythonREPL(timeout=5.0)

# Stateful multi-turn code execution
res1 = repl.execute("data = [10, 20, 30, 40]")
res2 = repl.execute("sum(data) / len(data)")
print(res2.output)  # 25.0

# NOOA Pass-by-reference bounded previews for large collections
previews = repl.get_bounded_previews()
print(previews)  # {'data': '<list len=4, sample=[10, 20, 30, 40]>'}
```

### 8. Tokenomics & Cost Amortization Engine

```python
from semantic_harness import TokenomicsTracker, AmortizationEngine, DynamicCostRouter, ModelTier

tracker = TokenomicsTracker()
tracker.set_pricing("gpt-4o", prompt_per_million=2.50, completion_per_million=10.00)

# Record turn usage
tracker.record_turn(
    turn_id="turn_1",
    model_name="gpt-4o",
    prompt_tokens=1200,
    completion_tokens=400,
    is_cache_hit=False
)

# Break-even threshold analysis: How many times must procedure run to beat compilation cost?
r_star = AmortizationEngine.break_even_threshold(
    compilation_cost_usd=0.05,
    frontier_turn_cost_usd=0.01,
    procedural_turn_cost_usd=0.0001
)
print(f"Break-even threshold r*: {r_star:.1f} runs")

# Dynamic Cost Router: Automatically routes between Cache, Local SLM, and Frontier
router = DynamicCostRouter(tracker, local_model="qwen2.5-coder:3b", frontier_model="gpt-4o")
tier, model = router.decide_tier(has_procedural_cache=False, current_retries=0)
print(f"Selected tier: {tier.value} with model: {model}")
```

### 9. Relational Knowledge Graph (KG) Memory

```python
from semantic_harness import GraphMemory

kg = GraphMemory(db_path=":memory:")

# Store entities and directed relations
kg.add_triplet("Alice", "works_at", "AcmeCorp", confidence=0.99)
kg.add_triplet("AcmeCorp", "acquired", "BetaLabs", confidence=0.95)

# Multi-hop breadth-first traversal (2 hops)
subgraph = kg.traverse_subgraph(["Alice"], max_hops=2)

# Inject clean relational markdown directly into SLM prompt context
context = kg.render_subgraph_context(["Alice"], max_hops=2)
print(context)
# ### Relational Knowledge Graph Context:
# - (Alice) --[works_at]--> (AcmeCorp) [conf: 0.99]
# - (AcmeCorp) --[acquired]--> (BetaLabs) [conf: 0.95]
```

### 10. CLI Operator Tooling, Mission Control & ROI Calculator

Semantic Harness includes a single production CLI binary (`semantic-harness` / `npx semantic-harness`):

```bash
# 1. Calculate token savings & procedural amortization ROI
semantic-harness roi --spend 25000 --model gpt-4o --repetition 0.45

# 2. Auto-detect host hardware accelerators & optimal local models
semantic-harness hardware

# 3. Inspect compiled procedural memory caches
semantic-harness cache inspect ./agent_cache.json

# 4. Launch Google-style minimalist Mission Control & Observability Dashboard
semantic-harness dashboard --port 8080 --open
```

The **Mission Control Dashboard** (also live on the documentation site) provides:
* **Tokenomics Telemetry**: Real-time meters for prompt, completion, and 78.2% bypassed tokens at $0.00 warm-path cost.
* **Model Fleet & Router**: Health, latency percentiles, and routing waterfall across Gemini, Claude, GPT, DeepSeek, and in-process local SLMs.
* **4-Tier Memory Visualizer**: Live byte sizes, progress meters, and compaction controls for Procedural (compiled ASTs), Semantic (PolarQuant 1-bit vectors, 32× compression), Episodic (ACT-R traces), and Working Memory (context window buffer).
* **Interactive Knowledge Graph**: Canvas visualizer with node click inspector displaying relational triples and executable AST code.
* **Turn Simulator**: Live simulator to test compiled procedure execution vs. cold LLM inference in real time.

---

## 🔷 TypeScript / Node SDK

### TypeScript Installation

```bash
npm install @ravii-teja/semantic-harness
```

### TypeScript Quickstart

```typescript
import { z } from "zod";
import {
  C2CSemantics,
  ProceduralMemory,
  createSemanticHarnessMiddleware,
  MCPAdapter,
  TrajectoryCompiler,
} from "@ravii-teja/semantic-harness";

// 1. Zod-powered C2C Validation
const UserSchema = z.object({
  userId: z.number(),
  username: z.string(),
  email: z.string().email(),
});

const user = C2CSemantics.validateAndMap(
  { userId: 101, username: "octocat", email: "octocat@github.com" },
  UserSchema
);

// 2. Vercel AI SDK Middleware (wrapLanguageModel)
const memory = new ProceduralMemory<string>();
const middleware = createSemanticHarnessMiddleware({
  memory,
  tenantId: "acme",
  schema: UserSchema,
});

// 3. Trajectory Compiler + Natural-Language Slot Extraction
const compiler = new TrajectoryCompiler();
```

---

## 📊 Feature Comparison

| Capability | Raw LLM Loop | LangGraph / CrewAI | Mem0 | **Semantic Harness** |
|---|:---:|:---:|:---:|:---:|
| **Drop-in `@step` Decorator** | ❌ | ❌ | ❌ | ✅ **Yes** |
| **C2C Step Validation** | ❌ | Manual | ❌ | ✅ **Automated + Feedback** |
| **Procedural Workflow Caching** | ❌ | ❌ | ❌ | ✅ **Yes (Skip LLMs in ~1µs)** |
| **Tokenomics & Cost Tracker** | ❌ | External | ❌ | ✅ **Break-Even ($r^*$) + Router** |
| **Relational Knowledge Graph** | ❌ | Manual RAG | ❌ | ✅ **SQLite Triplets + 2-Hop BFS** |
| **3-Tier Memory (Short/Long/Proc)** | ❌ | Partial | LTM only | ✅ **Unified Cognitive Hierarchy** |
| **Context Token Budget Engine** | ❌ | Manual | ❌ | ✅ **Dynamic Trimming** |
| **CodeAct REPL Sandbox** | ❌ | External | ❌ | ✅ **Built-in Stateful** |
| **Pass-by-Reference Previews** | ❌ | ❌ | ❌ | ✅ **NOOA Bounded Summary** |
| **Small Model (<3B) Optimized** | ❌ | ❌ | ❌ | ✅ **Yes (Proven 96.8%)** |
| **Deterministic JSONL Logs** | ❌ | ❌ | ❌ | ✅ **Event Bus Auditing** |

---

## 🧪 Verification & Tests

![Semantic Harness Empirical Benchmark Results](./docs/figures/semantic_harness_benchmark.png)

Run the full system unit test suite (222+ Python tests & 13 Node.js tests):

```bash
cd semantic-harness/python
pytest -v
```

Run Node.js / TypeScript typecheck, build, and tests:
```bash
cd semantic-harness/npm
npm run typecheck && npm run build && npm test
```

---

## 📚 Research Paper & Foundations

Read the full technical paper: [**Semantic Harness: Cognitive Middleware and Procedural Acceleration for Agentic Systems**](./docs/SEMANTIC_HARNESS_PAPER.md)

Semantic Harness synthesizes three pioneering systems into a production-grade agent harness:

1. **DeepSeek Harness (DSH)** — Capability-seam architecture, waterfall event lifecycle, session logs as ground truth, and proactive guard plugins.
2. **NVIDIA Object-Oriented Agents (NOOA)** — Class-as-agent patterns, CodeAct REPL execution, static/dynamic context splitting for KV-cache reuse, and ACT-R activation-ranked memory.
3. **Google TurboQuant / PolarQuant** — Information-theoretic quantization and extreme KV compression paradigms informing our quantized procedural indexing roadmap.

---

## 📖 Citation

If you use **Semantic Harness** or the **Chaos to Clarity (C2C)** cognitive middleware runtime in your research or production systems, please cite the research paper:

```bibtex
@software{semantic-harness,
  author       = {Bankupalli, Ravi Teja},
  title        = {{semantic-harness: Cognitive Middleware and Procedural Acceleration Runtime for Autonomous AI Agents}},
  month        = dec,
  year         = 2026,
  publisher    = {Zenodo},
  version      = {0.5.0},
  doi          = {10.5281/zenodo.19414309},
  url          = {https://zenodo.org/records/19414309}
}
```

**APA Format:**
> Bankupalli, R. T. (2026). *semantic-harness: Cognitive Middleware and Procedural Acceleration Runtime for Autonomous AI Agents* (Version 0.5.0) [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.19414309

---

## 📄 License

MIT License. Copyright (c) 2026 Bankupalli Ravi Teja.
