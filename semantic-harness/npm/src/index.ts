// Core
export { Agent } from "./agent.js";
export type { AgentConfig, AgentMessage, AgentResponse } from "./agent.js";
export {
  allowsAutomatedReuse,
  computeProcedureDigest,
} from "./core/ir.js";
export type {
  ProcedureIR,
  ProcedureLifecycle,
  ProcedureStep,
  SideEffectClass,
} from "./core/ir.js";

// Compiler & Slot Extraction
export { SlotExtractor, TrajectoryCompiler } from "./compiler/trace_compiler.js";
export type {
  AgentTrace,
  ParameterTemplate,
  TraceStep,
} from "./compiler/trace_compiler.js";

// Memory
export { ShortTermMemory } from "./memory/short_term.js";
export type { TurnItem } from "./memory/short_term.js";
export { LongTermMemory } from "./memory/long_term.js";
export type { LongTermMemoryItem } from "./memory/long_term.js";
export { ProceduralMemory, SemanticProceduralMemory } from "./memory/procedural.js";
export type { CachedProcedure, LookupOptions, ProcedurePrecondition } from "./memory/procedural.js";
export {
  PolarQuantizer,
  SemanticFeatureEmbedder,
  TurboQuantVectorIndex,
} from "./memory/turbo_quant.js";
export type { QuantizedVector, SearchResult } from "./memory/turbo_quant.js";

// Semantics
export { C2CSemantics } from "./semantics/c2c_semantics.js";

// Strategies
export * from "./strategies/index.js";

// Tokenomics
export {
  TokenomicsTracker,
  AmortizationEngine,
  DynamicCostRouter,
  ModelTier,
  DEFAULT_PRICING,
} from "./core/tokenomics.js";
export type { ModelPricing, TokenUsageRecord } from "./core/tokenomics.js";

// Knowledge Graph
export { GraphMemory } from "./memory/graph.js";
export type { GraphEntity, GraphTriplet } from "./memory/graph.js";

// Hardware
export { HardwareDetector } from "./core/hardware.js";
export type { HardwareProfile, AcceleratorType } from "./core/hardware.js";

// Adapters & Middleware
export { expressSemanticHarness } from "./core/express_middleware.js";
export type { ExpressMiddlewareOptions } from "./core/express_middleware.js";
export { createSemanticHarnessMiddleware } from "./adapters/vercel_ai.js";
export type {
  VercelAIMiddlewareOptions,
  VercelLanguageModelMiddleware,
} from "./adapters/vercel_ai.js";
export {
  LATEST_MCP_VERSION,
  MCPAdapter,
  MCPAuthorizationError,
  MCPProxy,
  MCPValidationError,
  SUPPORTED_MCP_VERSIONS,
  sanitizeToolDescription,
} from "./adapters/mcp.js";
export type { MCPToolDefinition } from "./adapters/mcp.js";

// CLI
export { main as runCli } from "./cli.js";

// Version
export const VERSION = "0.5.0";
