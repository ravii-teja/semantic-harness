# ⚡ Semantic Harness (TypeScript / Node.js)

[![npm version](https://img.shields.io/npm/v/@ravii-teja/semantic-harness.svg?color=blue)](https://www.npmjs.com/package/@ravii-teja/semantic-harness)
[![TypeScript](https://img.shields.io/badge/typescript-5.0+-3178C6.svg)]()
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

> TypeScript / Node.js runtime (`v0.5.0`) for **Semantic Harness** — Vercel AI SDK `wrapLanguageModel` middleware, MCP `2026-07-28` server & guard proxy, `TrajectoryCompiler` + natural-language `SlotExtractor`, Zod C2C validation, Express middleware, TurboQuant PolarQuant indexing, and multi-tier agent memory.

---

## 📦 Installation

```bash
npm install @ravii-teja/semantic-harness
```

---

## 🚀 Usage

### 1. Vercel AI SDK Middleware (`wrapLanguageModel`)

```typescript
import { createSemanticHarnessMiddleware, ProceduralMemory } from "@ravii-teja/semantic-harness";

const memory = new ProceduralMemory<string>();
const middleware = createSemanticHarnessMiddleware({
  memory,
  tenantId: "acme",
});
// Pass into Vercel AI SDK wrapLanguageModel({ model, middleware })
```

### 2. Trajectory Compiler & Natural-Language Slot Extraction

```typescript
import { TrajectoryCompiler } from "@ravii-teja/semantic-harness";

const compiler = new TrajectoryCompiler();
const ir = compiler.compile({
  traceId: "tr_1",
  taskIntent: "Fetch sales for North America",
  inputs: { region: "North America" },
  steps: [{ id: "s0", toolName: "query_db", toolArgs: { region: "North America" }, sideEffect: "read" }],
  finalOutput: { revenue: 500 },
});

const match = compiler.slotExtractor.match("Fetch sales for Europe");
if (match) {
  await compiler.executePlan(ir, match.params, (tool, args) => runTool(tool, args));
}
```

### 3. MCP Adapter & Guard Proxy

```typescript
import { MCPAdapter, MCPProxy } from "@ravii-teja/semantic-harness";

const proxy = new MCPProxy(upstreamHandler);
// Automatically quarantines prompt-injected tools and caches verified read calls
```

### 4. Zod-Powered C2C Semantic Validation & Express Middleware

```typescript
import { z } from "zod";
import { C2CSemantics, expressSemanticHarness } from "@ravii-teja/semantic-harness";

const PlanSchema = z.object({
  title: z.string(),
  steps: z.array(z.string()),
  estimatedMinutes: z.number(),
});

const plan = C2CSemantics.validateAndMap(
  {
    title: "Deploy Service",
    steps: ["Build image", "Push to registry", "Apply Helm chart"],
    estimatedMinutes: 15,
  },
  PlanSchema
);
```

---

## 🧪 Building, Typechecking & Testing

```bash
npm run typecheck && npm run build && npm test
```

---

## 📄 License

MIT License. Copyright (c) 2026 Bankupalli Ravi Teja.
