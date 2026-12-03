"""Semantic Harness: Cognitive middleware and procedural runtime for autonomous AI agents."""

from semantic_harness.__version__ import __version__
from semantic_harness.adapters import (
    MCPAdapter,
    MCPAuthorizationError,
    MCPProxy,
    MCPServerRuntime,
    MCPToolDefinition,
    MCPValidationError,
    ProceduralNodeInterceptor,
    SubprocessMCPTransport,
    create_mcp_asgi_app,
    default_intent_extractor,
    sanitize_tool_description,
    wrap_langgraph_node,
)
from semantic_harness.cloud import (
    CloudFactory,
    get_cloud,
)
from semantic_harness.compiler import (
    AgentTrace,
    ParameterTemplate,
    SlotExtractor,
    SlotSpec,
    TraceStep,
    TrajectoryCompiler,
)
from semantic_harness.core.agent import Agent, AgentConfig
from semantic_harness.core.events import Event, EventBus, EventType
from semantic_harness.core.hardware import (
    AcceleratorType,
    HardwareDetector,
    HardwareProfile,
    get_default_local_model,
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
from semantic_harness.core.lifecycle import (
    LifecycleManager,
    PromotionError,
)
from semantic_harness.core.orchestrator import (
    AgentOrchestrator,
)
from semantic_harness.core.persistence import JSONLSessionLog
from semantic_harness.core.shadow import ShadowObservation, ShadowVerificationRunner
from semantic_harness.core.tokenomics import (
    AmortizationEngine,
    DynamicCostRouter,
    ModelPricing,
    ModelTier,
    TokenomicsTracker,
    TokenUsageRecord,
)
from semantic_harness.execution.codeact import CodeActStrategy, extract_code
from semantic_harness.execution.isolated import (
    IsolatedExecutionResult,
    IsolatedExecutor,
    SandboxPolicy,
    SandboxUnavailableError,
)
from semantic_harness.execution.repl import ExecutionResult, PythonREPL, REPLResult
from semantic_harness.guard.fuzzer import FuzzResult, PreconditionFuzzer
from semantic_harness.integrations import (
    SemanticHarnessLiteLLMCallback,
    SemanticHarnessMiddleware,
    create_proxy_app,
    procedural_route,
    wrap,
    wrap_anthropic,
    wrap_openai,
)
from semantic_harness.memory.graph import (
    Entity,
    GraphMemory,
    Triplet,
)
from semantic_harness.memory.graph_pg import PostgresGraphMemory
from semantic_harness.memory.long_term import LongTermMemory, MemoryItem
from semantic_harness.memory.procedural import (
    CachedProcedure,
    CompiledProcedure,
    ProceduralMemory,
    ProcedurePrecondition,
    ReuseExplanation,
    ReuseStatus,
    SemanticProceduralMemory,
)
from semantic_harness.memory.short_term import ShortTermMemory
from semantic_harness.memory.turbo_quant import (
    PolarQuantizer,
    QuantizedVector,
    SemanticFeatureEmbedder,
    TurboQuantVectorIndex,
)
from semantic_harness.middleware import SemanticLayer, record_trace_step, step
from semantic_harness.providers import (
    AnthropicProvider,
    BaseProvider,
    HuggingFaceProvider,
    MLXProvider,
    OllamaProvider,
    OpenAIProvider,
    ProviderResponse,
    TorchProvider,
    get_provider,
)
from semantic_harness.security import (
    ANONYMOUS_CONTEXT,
    SYSTEM_CONTEXT,
    AuthConfig,
    AuthResolver,
    Permission,
    PermissionDeniedError,
    Role,
    SecurityContext,
    expand_permissions,
    get_resolver,
    require_permission,
)
from semantic_harness.security import (
    resolve as resolve_token,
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
from semantic_harness.semantics.c2c import C2CValidationResult, C2CValidator, extract_json
from semantic_harness.telemetry import (
    HAS_OTEL_API,
    GenAIAttributes,
    MetricsCollector,
    SemanticTracer,
    Span,
    configure_otlp_exporter,
    get_metrics_collector,
    get_tracer,
)
from semantic_harness.tools import ToolRegistry, function_to_schema, tool
from semantic_harness.tools_sql import (
    SQLDatabaseTool,
    SQLResult,
)
from semantic_harness.verifier.independent import (
    IndependentVerifier,
    TestCase,
    VerificationEvidence,
    VerificationTestCase,
)
from semantic_harness.visualization import (
    KnowledgeGraphVisualizer,
    ProceduralGraphVisualizer,
    render_procedural_graph,
)

__all__ = [
    "__version__",
    "step",
    "record_trace_step",
    "SemanticLayer",
    "ShadowObservation",
    "ShadowVerificationRunner",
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
    "configure_otlp_exporter",
    "HAS_OTEL_API",
    "GenAIAttributes",
    "SemanticHarnessMiddleware",
    "procedural_route",
    "create_proxy_app",
    "wrap",
    "wrap_openai",
    "wrap_anthropic",
    "SemanticHarnessLiteLLMCallback",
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
    "SlotExtractor",
    "ParameterTemplate",
    "SlotSpec",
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
    "SandboxPolicy",
    "SandboxUnavailableError",
    # Adapters (SH-012 & SH-013)
    "ProceduralNodeInterceptor",
    "wrap_langgraph_node",
    "default_intent_extractor",
    "MCPAdapter",
    "MCPServerRuntime",
    "MCPProxy",
    "SubprocessMCPTransport",
    "create_mcp_asgi_app",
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
