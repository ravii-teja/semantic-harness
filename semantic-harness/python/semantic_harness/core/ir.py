"""Typed Procedure Intermediate Representation (Procedure IR v1).

Addresses SH-006 & SH-010:
Defines the canonical, typed, versioned, and signed procedure contract.

Key invariants:
1. Canonical schema, explicit parameter bindings, pinned dependency and tool versions.
2. Mandatory side-effect classification (pure, read, idempotent_write, non_idempotent_write, irreversible).
   Default automated reuse is permitted ONLY for pure/read.
3. Explicit lifecycle states (observed -> candidate -> compiled -> tested -> verified -> shadow -> active -> suspended/revoked).
4. Deterministic artifact digest (SHA-256 over canonical JSON).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class SideEffectClass(str, Enum):
    """Side effect classification for procedure steps and procedures."""
    PURE = "pure"
    READ = "read"
    IDEMPOTENT_WRITE = "idempotent_write"
    NON_IDEMPOTENT_WRITE = "non_idempotent_write"
    IRREVERSIBLE = "irreversible"

    @property
    def allows_automated_reuse(self) -> bool:
        """Only pure and read paths are eligible for default automated reuse."""
        return self in (SideEffectClass.PURE, SideEffectClass.READ)


class RiskTier(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ProcedureLifecycle(str, Enum):
    """Procedure promotion and execution lifecycle states."""
    OBSERVED = "observed"
    CANDIDATE = "candidate"
    COMPILED = "compiled"
    TESTED = "tested"
    VERIFIED = "verified"
    SHADOW = "shadow"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    REVOKED = "revoked"

    @property
    def is_executable(self) -> bool:
        """Only ACTIVE (and SHADOW for shadow runs) can be executed."""
        return self in (ProcedureLifecycle.ACTIVE, ProcedureLifecycle.SHADOW)


@dataclass
class ProcedureStep:
    """A discrete, typed step in a compiled procedure."""
    id: str
    tool_ref: str | None = None  # e.g. "invoice.read@1.2.0"
    executor_ref: str | None = None  # e.g. "python_code@sha256:..."
    code: str | None = None  # executable python snippet if executor_ref
    args_template: dict[str, Any] = field(default_factory=dict)  # {"invoice_id": "$invoice_id"}
    side_effect: SideEffectClass = SideEffectClass.PURE
    output_key: str | None = None  # variable name to store step result in scope


@dataclass
class PreconditionContract:
    required_permissions: list[str] = field(default_factory=list)
    environment_fingerprint: str | None = None
    data_freshness_ttl_seconds: int = 300
    schema_fingerprint: str | None = None
    tool_signatures: dict[str, str] = field(default_factory=dict)


@dataclass
class PostconditionContract:
    verifier_ref: str | None = None
    output_schema_ref: str | None = None
    assertions: list[str] = field(default_factory=list)


@dataclass
class ExecutionPolicy:
    risk_tier: RiskTier = RiskTier.LOW
    timeout_ms: int = 5000
    network_policy: str = "deny_by_default"
    allow_automated_retry: bool = True
    idempotency_key_header: str | None = None


@dataclass
class ProcedureIR:
    """Canonical Typed Procedure Intermediate Representation (v1)."""
    api_version: str = "semantic-harness/v1"
    procedure_id: str = ""
    version: str = "1.0.0"
    artifact_digest: str = ""
    owner_tenant: str = "__default__"
    source_trace_ids: list[str] = field(default_factory=list)
    input_schema: dict[str, Any] = field(default_factory=dict)
    output_schema: dict[str, Any] = field(default_factory=dict)
    parameters: list[str] = field(default_factory=list)  # e.g. ["invoice_id", "currency"]
    steps: list[ProcedureStep] = field(default_factory=list)
    preconditions: PreconditionContract = field(default_factory=PreconditionContract)
    postconditions: PostconditionContract = field(default_factory=PostconditionContract)
    execution: ExecutionPolicy = field(default_factory=ExecutionPolicy)
    lifecycle: ProcedureLifecycle = ProcedureLifecycle.COMPILED
    verification_evidence_ref: str | None = None
    policy_version: str = "1.0.0"
    revocation_reason: str | None = None

    @property
    def side_effect(self) -> SideEffectClass:
        """Overall side effect is the maximum impact of any constituent step."""
        priority = [
            SideEffectClass.IRREVERSIBLE,
            SideEffectClass.NON_IDEMPOTENT_WRITE,
            SideEffectClass.IDEMPOTENT_WRITE,
            SideEffectClass.READ,
            SideEffectClass.PURE,
        ]
        if not self.steps:
            return SideEffectClass.PURE
        for p in priority:
            if any(step.side_effect == p for step in self.steps):
                return p
        return SideEffectClass.PURE

    def compute_digest(self) -> str:
        """Compute deterministic SHA-256 artifact digest over canonical JSON."""
        d = self.to_dict()
        d.pop("artifact_digest", None)  # exclude digest from its own hash calculation
        canonical_str = json.dumps(d, sort_keys=True, separators=(",", ":"))
        digest = f"sha256:{hashlib.sha256(canonical_str.encode()).hexdigest()}"
        self.artifact_digest = digest
        return digest

    def to_dict(self) -> dict[str, Any]:
        """Serialize to standard JSON-compatible dictionary."""
        def _serialize(obj: Any) -> Any:
            if isinstance(obj, Enum):
                return obj.value
            if isinstance(obj, list):
                return [_serialize(x) for x in obj]
            if isinstance(obj, dict):
                return {k: _serialize(v) for k, v in obj.items()}
            if hasattr(obj, "__dataclass_fields__"):
                return {k: _serialize(getattr(obj, k)) for k in obj.__dataclass_fields__}
            return obj

        return _serialize(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProcedureIR:
        """Deserialize from canonical dictionary."""
        steps = [
            ProcedureStep(
                id=s["id"],
                tool_ref=s.get("tool_ref"),
                executor_ref=s.get("executor_ref"),
                code=s.get("code"),
                args_template=s.get("args_template", {}),
                side_effect=SideEffectClass(s.get("side_effect", "pure")),
                output_key=s.get("output_key"),
            )
            for s in data.get("steps", [])
        ]
        precond = data.get("preconditions", {})
        postcond = data.get("postconditions", {})
        exec_pol = data.get("execution", {})

        ir = cls(
            api_version=data.get("api_version", "semantic-harness/v1"),
            procedure_id=data.get("procedure_id", ""),
            version=data.get("version", "1.0.0"),
            artifact_digest=data.get("artifact_digest", ""),
            owner_tenant=data.get("owner_tenant", "__default__"),
            source_trace_ids=data.get("source_trace_ids", []),
            input_schema=data.get("input_schema", {}),
            output_schema=data.get("output_schema", {}),
            parameters=data.get("parameters", []),
            steps=steps,
            preconditions=PreconditionContract(
                required_permissions=precond.get("required_permissions", []),
                environment_fingerprint=precond.get("environment_fingerprint"),
                data_freshness_ttl_seconds=precond.get("data_freshness_ttl_seconds", 300),
                schema_fingerprint=precond.get("schema_fingerprint"),
                tool_signatures=precond.get("tool_signatures", {}),
            ),
            postconditions=PostconditionContract(
                verifier_ref=postcond.get("verifier_ref"),
                output_schema_ref=postcond.get("output_schema_ref"),
                assertions=postcond.get("assertions", []),
            ),
            execution=ExecutionPolicy(
                risk_tier=RiskTier(exec_pol.get("risk_tier", "low")),
                timeout_ms=exec_pol.get("timeout_ms", 5000),
                network_policy=exec_pol.get("network_policy", "deny_by_default"),
                allow_automated_retry=exec_pol.get("allow_automated_retry", True),
                idempotency_key_header=exec_pol.get("idempotency_key_header"),
            ),
            lifecycle=ProcedureLifecycle(data.get("lifecycle", "compiled")),
            verification_evidence_ref=data.get("verification_evidence_ref"),
            policy_version=data.get("policy_version", "1.0.0"),
            revocation_reason=data.get("revocation_reason"),
        )
        if not ir.artifact_digest:
            ir.compute_digest()
        return ir
