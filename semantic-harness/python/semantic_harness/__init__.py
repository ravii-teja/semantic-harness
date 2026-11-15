"""Semantic Harness: Cognitive middleware and procedural runtime for autonomous AI agents."""

from semantic_harness.__version__ import __version__
from semantic_harness.middleware import step, SemanticLayer
from semantic_harness.core.agent import Agent, AgentConfig
from semantic_harness.core.events import Event, EventBus, EventType
from semantic_harness.core.persistence import JSONLSessionLog
from semantic_harness.tools import ToolRegistry, tool, function_to_schema
from semantic_harness.semantics.c2c import C2CValidator, C2CValidationResult, extract_json
from semantic_harness.memory.procedural import (
    ProceduralMemory,
    SemanticProceduralMemory,
    CachedProcedure,
    CompiledProcedure,
    ProcedurePrecondition,
    ReuseExplanation,
    ReuseStatus,
)
from semantic_harness.memory.long_term import LongTermMemory, MemoryItem
from semantic_harness.memory.short_term import ShortTermMemory
from semantic_harness.memory.turbo_quant import (
    PolarQuantizer,
    QuantizedVector,
    SemanticFeatureEmbedder,
    TurboQuantVectorIndex,
)
from semantic_harness.execution.repl import PythonREPL, REPLResult, ExecutionResult
from semantic_harness.execution.codeact import extract_code, CodeActStrategy
from semantic_harness.visualization import (
    ProceduralGraphVisualizer,
    render_procedural_graph,
    KnowledgeGraphVisualizer,
)
from semantic_harness.core.hardware import (
    HardwareDetector,
    HardwareProfile,
    AcceleratorType,
    get_default_local_model,
)
from semantic_harness.core.tokenomics import (
    TokenomicsTracker,
    AmortizationEngine,
    DynamicCostRouter,
    ModelTier,
    ModelPricing,
    TokenUsageRecord,
)
from semantic_harness.memory.graph import (
    GraphMemory,
    Entity,
    Triplet,
)
from semantic_harness.memory.graph_pg import PostgresGraphMemory
from semantic_harness.guard.fuzzer import PreconditionFuzzer, FuzzResult
from semantic_harness.providers import (
    BaseProvider,
    ProviderResponse,
    OpenAIProvider,
    AnthropicProvider,
    OllamaProvider,
    HuggingFaceProvider,
    MLXProvider,
    TorchProvider,
    get_provider,
)
from semantic_harness.telemetry import (
    GenAIAttributes,
    MetricsCollector,
    get_metrics_collector,
    SemanticTracer,
    Span,
    get_tracer,
)
from semantic_harness.integrations.fastapi import (
    SemanticHarnessMiddleware,
    procedural_route,
)
from semantic_harness.tools_sql import (
    SQLDatabaseTool,
    SQLResult,
)
from semantic_harness.core.orchestrator import (
    AgentOrchestrator,
)
from semantic_harness.security import (
    SecurityContext,
    Role,
    Permission,
    expand_permissions,
    ANONYMOUS_CONTEXT,
    SYSTEM_CONTEXT,
    require_permission,
    PermissionDeniedError,
    AuthConfig,
    AuthResolver,
    get_resolver,
    resolve as resolve_token,
)
from semantic_harness.cloud import (
    CloudFactory,
    get_cloud,
)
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
from semantic_harness.compiler.trace_compiler import (
    AgentTrace,
    TraceStep,
    TrajectoryCompiler,
)
from semantic_harness.verifier.independent import (
    IndependentVerifier,
    TestCase,
    VerificationEvidence,
    VerificationTestCase,
)
from semantic_harness.core.lifecycle import (
    LifecycleManager,
    PromotionError,
)
from semantic_harness.execution.isolated import (
    IsolatedExecutionResult,
    IsolatedExecutor,
)
from semantic_harness.adapters import (
    MCPAdapter,
    MCPAuthorizationError,
    MCPToolDefinition,
    MCPValidationError,
    ProceduralNodeInterceptor,
    default_intent_extractor,
    sanitize_tool_description,
    wrap_langgraph_node,
)
from semantic_harness.security.policy import (
    BasePolicyEngine,
    CedarPolicyEngine,
    LocalRulePolicyEngine,
    OPAPolicyEngine,
    PolicyDecision,
    PolicyEvaluationResult,
    PolicyRequest,
    get_policy_engine,
    set_policy_engine,
)


__all__ = [
    "__version__",
    "step",
    "SemanticLayer",
    "Agent",
    "AgentConfig",
    "HardwareDetector",
    "HardwareProfile",
    "AcceleratorType",
    "get_default_local_model",
    "Event",
    "EventBus",
    "EventType",
    "JSONLSessionLog",
    "ToolRegistry",
    "tool",
    "function_to_schema",
    "C2CValidator",
    "C2CValidationResult",
    "extract_json",
    "ProceduralMemory",
    "SemanticProceduralMemory",
    "CachedProcedure",
    "CompiledProcedure",
    "ProcedurePrecondition",
    "ReuseExplanation",
    "ReuseStatus",
    "LongTermMemory",
    "MemoryItem",
    "ShortTermMemory",
    "PolarQuantizer",
    "QuantizedVector",
    "SemanticFeatureEmbedder",
    "TurboQuantVectorIndex",
    "PythonREPL",
    "REPLResult",
    "ExecutionResult",
    "extract_code",
    "CodeActStrategy",
    "ProceduralGraphVisualizer",
    "render_procedural_graph",
    "KnowledgeGraphVisualizer",
    "BaseProvider",
    "ProviderResponse",
    "OpenAIProvider",
    "AnthropicProvider",
    "OllamaProvider",
    "HuggingFaceProvider",
    "MLXProvider",
    "TorchProvider",
    "get_provider",
    "TokenomicsTracker",
    "AmortizationEngine",
    "DynamicCostRouter",
    "ModelTier",
    "ModelPricing",
    "TokenUsageRecord",
    "GraphMemory",
    "PostgresGraphMemory",
    "Entity",
    "Triplet",
    "PreconditionFuzzer",
    "FuzzResult",
    "MetricsCollector",
    "get_metrics_collector",
    "SemanticTracer",
    "Span",
    "get_tracer",
    "GenAIAttributes",
    "SemanticHarnessMiddleware",
    "procedural_route",
    "SQLDatabaseTool",
    "SQLResult",
    "AgentOrchestrator",
    # Security / RBAC
    "SecurityContext",
    "Role",
    "Permission",
    "expand_permissions",
    "ANONYMOUS_CONTEXT",
    "SYSTEM_CONTEXT",
    "require_permission",
    "PermissionDeniedError",
    "AuthConfig",
    "AuthResolver",
    "get_resolver",
    "resolve_token",
    # Multi-Cloud SDK
    "CloudFactory",
    "get_cloud",
    # Procedure IR & Side-Effect Contracts (SH-006 & SH-010)
    "ProcedureIR",
    "ProcedureStep",
    "PreconditionContract",
    "PostconditionContract",
    "ExecutionPolicy",
    "ProcedureLifecycle",
    "SideEffectClass",
    "RiskTier",
    # Trajectory Compiler & Verification (SH-007 & SH-008)
    "TrajectoryCompiler",
    "AgentTrace",
    "TraceStep",
    "IndependentVerifier",
    "TestCase",
    "VerificationTestCase",
    "VerificationEvidence",
    # Lifecycle & Promotion (SH-009)
    "LifecycleManager",
    "PromotionError",
    # Isolated Execution Sandbox (SH-001)
    "IsolatedExecutor",
    "IsolatedExecutionResult",
    # Adapters (SH-012 & SH-013)
    "ProceduralNodeInterceptor",
    "wrap_langgraph_node",
    "default_intent_extractor",
    "MCPAdapter",
    "MCPToolDefinition",
    "MCPValidationError",
    "MCPAuthorizationError",
    "sanitize_tool_description",
    # Policy Engines (SH-011)
    "BasePolicyEngine",
    "LocalRulePolicyEngine",
    "OPAPolicyEngine",
    "CedarPolicyEngine",
    "PolicyDecision",
    "PolicyRequest",
    "PolicyEvaluationResult",
    "get_policy_engine",
    "set_policy_engine",
]
