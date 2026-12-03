"""Procedural memory — compile verified workflows, enforce environment & schema invariants, and explain reuse."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from semantic_harness.memory.turbo_quant import (
    QuantizedVector,
    TurboQuantVectorIndex,
)


class ReuseStatus(str, Enum):
    """Explainable status for procedural memory reuse decisions."""
    REUSED = "reused"
    CACHE_MISS = "cache_miss"
    UNRELIABLE = "unreliable"
    SCHEMA_MISMATCH = "schema_mismatch"
    TOOL_VERSION_MISMATCH = "tool_version_mismatch"
    ENVIRONMENT_MISMATCH = "environment_mismatch"
    LOW_SIMILARITY = "low_similarity"
    TENANT_MISMATCH = "tenant_mismatch"
    PERMISSION_DENIED = "permission_denied"
    REVOKED = "revoked"
    SIDE_EFFECT_DENIED = "side_effect_denied"
    MISSING_REQUIRED_CONTEXT = "missing_required_context"


@dataclass
class ReuseExplanation:
    """Detailed audit trace for why a compiled procedure was reused or rejected."""
    status: ReuseStatus
    intent: str
    procedure_id: str | None = None
    similarity_score: float = 0.0
    matched_intent: str | None = None
    confidence: float = 0.0
    reasons: list[str] = field(default_factory=list)
    rejection_reason: str | None = None
    extracted_params: dict[str, Any] = field(default_factory=dict)

    @property
    def is_reused(self) -> bool:
        return self.status == ReuseStatus.REUSED


@dataclass
class ProcedurePrecondition:
    """Preconditions and environment invariants required to safely reuse a procedure.

    Hardened for SH-002 and SH-003:
    When a procedure declares required schema, tools, environment, tenant, or permissions,
    missing context MUST FAIL-CLOSED (deny reuse) instead of silently skipping.
    """
    schema_fingerprint: str | None = None
    tool_signatures: dict[str, str] = field(default_factory=dict)
    env_keys: list[str] = field(default_factory=list)
    tenant_id: str | None = None
    required_permissions: list[str] = field(default_factory=list)
    environment_fingerprint: str | None = None
    side_effect_class: str = "pure"  # pure, read, idempotent_write, non_idempotent_write, irreversible
    min_confidence: float = 0.8
    min_success_count: int = 3

    def matches(
        self,
        schema_fingerprint: str | None = None,
        tool_signatures: dict[str, str] | None = None,
        available_env: dict[str, Any] | None = None,
        tenant_id: str | None = None,
        caller_permissions: set[str] | list[str] | None = None,
        environment_fingerprint: str | None = None,
        fail_closed: bool = True,
    ) -> tuple[bool, str | None]:
        """Verify if current execution context matches preconditions.

        In fail-closed mode (default):
        If this procedure requires a context (e.g. schema, tool signature, env, tenant, perm),
        and the caller omits it (passes None), reuse is strictly DENIED.
        """
        # 1. Tenant boundary enforcement
        if self.tenant_id and self.tenant_id != "__default__":
            if not tenant_id:
                if fail_closed:
                    return False, f"Missing tenant context: procedure is bound to tenant '{self.tenant_id}'"
            elif tenant_id != self.tenant_id:
                return False, f"Tenant boundary violation: expected '{self.tenant_id}', got '{tenant_id}'"

        # 2. Side-effect class enforcement (mutations without idempotency forbidden)
        if self.side_effect_class in ("non_idempotent_write", "irreversible"):
            return False, f"Automated reuse denied for side-effect class '{self.side_effect_class}'"

        # 3. Schema fingerprint check (fail-closed if required but missing)
        if self.schema_fingerprint is not None:
            if schema_fingerprint is None:
                if fail_closed:
                    return False, f"Missing required schema fingerprint: procedure requires '{self.schema_fingerprint}'"
            elif self.schema_fingerprint != schema_fingerprint:
                return False, f"Schema fingerprint mismatch: expected {self.schema_fingerprint}, got {schema_fingerprint}"

        # 4. Tool signatures check (fail-closed if required but missing)
        if self.tool_signatures:
            if tool_signatures is None:
                if fail_closed:
                    return False, f"Missing required tool signatures: procedure requires tools {list(self.tool_signatures.keys())}"
            else:
                for tool_name, expected_sig in self.tool_signatures.items():
                    if tool_name not in tool_signatures:
                        return False, f"Required tool '{tool_name}' missing from execution environment"
                    if tool_signatures[tool_name] != expected_sig:
                        return False, f"Tool signature altered for '{tool_name}'"

        # 5. Environment keys check (fail-closed if required but missing)
        if self.env_keys:
            if available_env is None:
                if fail_closed:
                    return False, f"Missing required environment context: procedure requires env keys {self.env_keys}"
            else:
                for k in self.env_keys:
                    if k not in available_env:
                        return False, f"Required environment variable or dependency '{k}' missing"

        # 6. Environment fingerprint check
        if self.environment_fingerprint is not None:
            if environment_fingerprint is None:
                if fail_closed:
                    return False, "Missing required environment fingerprint: fail-closed denial"
            elif self.environment_fingerprint != environment_fingerprint:
                return False, f"Environment fingerprint mismatch: expected {self.environment_fingerprint}, got {environment_fingerprint}"

        # 7. Required permissions check
        if self.required_permissions:
            if caller_permissions is None:
                if fail_closed:
                    return False, f"Missing permissions context: procedure requires {self.required_permissions}"
            else:
                caller_set = set(caller_permissions)
                for perm in self.required_permissions:
                    if perm not in caller_set:
                        return False, f"Caller lacks required permission: '{perm}'"

        return True, None


@dataclass
class CompiledProcedure:
    """A verified, parameterized, and guarded execution trajectory."""
    intent_hash: str
    intent_text: str
    trajectory: Any  # The compiled execution steps or verified result
    tenant_id: str = "__default__"
    parameters: dict[str, Any] = field(default_factory=dict)
    preconditions: ProcedurePrecondition = field(default_factory=ProcedurePrecondition)
    success_count: int = 0
    failure_count: int = 0
    created_at: float = field(default_factory=time.time)
    last_used: float = field(default_factory=time.time)
    quantized_vector: QuantizedVector | None = None
    similarity: float = 1.0  # 1.0 for exact, or cosine score for fuzzy
    revoked: bool = False
    revocation_reason: str | None = None
    ir_dict: dict[str, Any] | None = None
    template_text: str | None = None
    template_slots: list[dict[str, Any]] = field(default_factory=list)

    @property
    def procedure(self) -> Any:
        """Backward-compatibility alias."""
        return self.trajectory

    @procedure.setter
    def procedure(self, value: Any) -> None:
        self.trajectory = value

    @property
    def side_effect_class(self) -> str:
        """Side-effect classification from preconditions."""
        return self.preconditions.side_effect_class

    @property
    def hit_count(self) -> int:
        """Total execution hits (successes + failures)."""
        return self.success_count + self.failure_count

    @property
    def confidence(self) -> float:
        """Confidence score based on success/failure ratio."""
        total = self.success_count + self.failure_count
        if total == 0:
            return 0.0
        return self.success_count / total

    @property
    def is_reliable(self) -> bool:
        """Checks if procedure meets minimum reliability requirements."""
        return (
            self.confidence >= self.preconditions.min_confidence
            and self.success_count >= self.preconditions.min_success_count
        )


# Backward-compatible alias for existing code
CachedProcedure = CompiledProcedure


class BaseProceduralStorage(ABC):
    """Abstract interface for procedural memory storage backends."""

    @abstractmethod
    def save_procedure(self, intent_hash: str, data: dict[str, Any]) -> None:
        """Persist or update a procedure record."""

    @abstractmethod
    def get_procedure(self, intent_hash: str) -> dict[str, Any] | None:
        """Fetch a procedure record by intent hash."""

    @abstractmethod
    def list_procedures(self) -> dict[str, dict[str, Any]]:
        """List all procedure records."""

    @abstractmethod
    def delete_procedure(self, intent_hash: str) -> bool:
        """Delete a procedure record."""


class DiskProceduralStorage(BaseProceduralStorage):
    """Atomic local disk persistence using temporary files and os.replace."""

    def __init__(self, filepath: str) -> None:
        self.filepath = filepath

    def save_procedure(self, intent_hash: str, data: dict[str, Any]) -> None:
        all_procs = self.list_procedures()
        all_procs[intent_hash] = data
        self._flush(all_procs)

    def get_procedure(self, intent_hash: str) -> dict[str, Any] | None:
        all_procs = self.list_procedures()
        return all_procs.get(intent_hash)

    def list_procedures(self) -> dict[str, dict[str, Any]]:
        if not os.path.exists(self.filepath):
            return {}
        try:
            with open(self.filepath, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, list):
                return {item.get("intent_hash", f"h_{i}"): item for i, item in enumerate(raw)}
            elif isinstance(raw, dict):
                return raw
            return {}
        except Exception:
            return {}

    def delete_procedure(self, intent_hash: str) -> bool:
        all_procs = self.list_procedures()
        if intent_hash in all_procs:
            del all_procs[intent_hash]
            self._flush(all_procs)
            return True
        return False

    def _flush(self, all_procs: dict[str, dict[str, Any]]) -> None:
        dirname = os.path.dirname(os.path.abspath(self.filepath))
        if dirname:
            os.makedirs(dirname, exist_ok=True)
        tmp = f"{self.filepath}.tmp"
        data_list = list(all_procs.values())
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data_list, f, indent=2)
        os.replace(tmp, self.filepath)


class RedisProceduralStorage(BaseProceduralStorage):
    """Distributed Redis-backed procedural cache storage for Kubernetes clusters."""

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379/0",
        key_prefix: str = "semantic_harness:proc:",
    ) -> None:
        self.redis_url = redis_url
        self.key_prefix = key_prefix
        self._client: Any = None
        self._in_memory_replica: dict[str, dict[str, Any]] = {}

        try:
            import redis
            self._client = redis.from_url(redis_url, decode_responses=True)
            self._client.ping()
        except Exception:
            self._client = None

    @property
    def is_connected(self) -> bool:
        return self._client is not None

    def save_procedure(self, intent_hash: str, data: dict[str, Any]) -> None:
        self._in_memory_replica[intent_hash] = data
        if self._client is not None:
            try:
                key = f"{self.key_prefix}{intent_hash}"
                self._client.set(key, json.dumps(data))
            except Exception:
                pass

    def get_procedure(self, intent_hash: str) -> dict[str, Any] | None:
        if self._client is not None:
            try:
                key = f"{self.key_prefix}{intent_hash}"
                val = self._client.get(key)
                if val:
                    return json.loads(val)
            except Exception:
                pass
        return self._in_memory_replica.get(intent_hash)

    def list_procedures(self) -> dict[str, dict[str, Any]]:
        res = dict(self._in_memory_replica)
        if self._client is not None:
            try:
                keys = self._client.keys(f"{self.key_prefix}*")
                for k in keys:
                    val = self._client.get(k)
                    if val:
                        h = k[len(self.key_prefix):]
                        res[h] = json.loads(val)
            except Exception:
                pass
        return res

    def delete_procedure(self, intent_hash: str) -> bool:
        existed = intent_hash in self._in_memory_replica
        self._in_memory_replica.pop(intent_hash, None)
        if self._client is not None:
            try:
                key = f"{self.key_prefix}{intent_hash}"
                deleted = self._client.delete(key)
                return deleted > 0 or existed
            except Exception:
                pass
        return existed


class ProceduralMemory:
    """
    Caches verified step-by-step workflows with TurboQuant / PolarQuant vector acceleration.

    THIS IS THE KEY DIFFERENTIATOR. When a small model encounters the same or semantically
    similar intent repeatedly, instead of burning tokens reasoning about it again,
    we return the cached verified result directly.

    Features:
    - O(1) Exact SHA-256 Intent Matching.
    - Sub-microsecond Fuzzy Semantic Matching via PolarQuant Compressed Vectors.
    - Automatic reliability confidence scoring and invalidation.

    Usage:
        proc = ProceduralMemory()

        # Cache after verified success:
        proc.cache("format CSV to JSON", procedure={"steps": [...]})
        proc.record_success("format CSV to JSON")
        proc.record_success("format CSV to JSON")
        proc.record_success("format CSV to JSON")

        # Exact or fuzzy lookup:
        hit = proc.lookup("please format this CSV data to JSON")
        if hit and hit.is_reliable:
            return hit.procedure  # Skips LLM inference entirely!
    """

    def __init__(
        self,
        vector_dim: int = 64,
        enable_fuzzy_search: bool = True,
        persist_path: str | None = None,
        storage: BaseProceduralStorage | None = None,
        redis_url: str | None = None,
        policy_engine: Any = None,
    ) -> None:
        self._lock = threading.RLock()
        self._cache: dict[str, CachedProcedure] = {}
        self.enable_fuzzy_search = enable_fuzzy_search
        self._vector_index = TurboQuantVectorIndex(dim=vector_dim)
        from semantic_harness.compiler.slot_extractor import SlotExtractor
        self._slot_extractor = SlotExtractor()
        self.persist_path = persist_path
        self.policy_engine = policy_engine

        if storage is not None:
            self.storage: BaseProceduralStorage | None = storage
        elif redis_url:
            self.storage = RedisProceduralStorage(redis_url=redis_url)
        elif persist_path:
            self.storage = DiskProceduralStorage(filepath=persist_path)
        else:
            self.storage = None

        if self.storage is not None:
            self._sync_from_storage()
        elif persist_path and os.path.exists(persist_path):
            self.load(persist_path)

    @staticmethod
    def _proc_to_dict(proc: CompiledProcedure) -> dict[str, Any]:
        return {
            "intent_hash": proc.intent_hash,
            "intent_text": proc.intent_text,
            "trajectory": proc.trajectory,
            "tenant_id": proc.tenant_id,
            "revoked": proc.revoked,
            "revocation_reason": proc.revocation_reason,
            "parameters": proc.parameters,
            "ir_dict": proc.ir_dict,
            "template_text": proc.template_text,
            "template_slots": proc.template_slots,
            "preconditions": {
                "schema_fingerprint": proc.preconditions.schema_fingerprint,
                "tool_signatures": proc.preconditions.tool_signatures,
                "env_keys": proc.preconditions.env_keys,
                "tenant_id": proc.preconditions.tenant_id,
                "required_permissions": proc.preconditions.required_permissions,
                "environment_fingerprint": proc.preconditions.environment_fingerprint,
                "side_effect_class": proc.preconditions.side_effect_class,
                "min_confidence": proc.preconditions.min_confidence,
                "min_success_count": proc.preconditions.min_success_count,
            },
            "success_count": proc.success_count,
            "failure_count": proc.failure_count,
            "created_at": proc.created_at,
            "last_used": proc.last_used,
        }

    def _dict_to_proc(self, item: dict[str, Any]) -> CompiledProcedure:
        pre_dict = item.get("preconditions", {})
        pre = ProcedurePrecondition(
            schema_fingerprint=pre_dict.get("schema_fingerprint"),
            tool_signatures=pre_dict.get("tool_signatures", {}),
            env_keys=pre_dict.get("env_keys", []),
            tenant_id=pre_dict.get("tenant_id"),
            required_permissions=pre_dict.get("required_permissions", []),
            environment_fingerprint=pre_dict.get("environment_fingerprint"),
            side_effect_class=pre_dict.get("side_effect_class", "pure"),
            min_confidence=pre_dict.get("min_confidence", 0.8),
            min_success_count=pre_dict.get("min_success_count", 3),
        )
        proc = CompiledProcedure(
            intent_hash=item["intent_hash"],
            intent_text=item.get("intent_text", ""),
            trajectory=item.get("trajectory"),
            tenant_id=item.get("tenant_id", "__default__"),
            parameters=item.get("parameters") or {},
            preconditions=pre,
            success_count=item.get("success_count", 0),
            failure_count=item.get("failure_count", 0),
            created_at=item.get("created_at", time.time()),
            last_used=item.get("last_used", time.time()),
            revoked=item.get("revoked", False),
            revocation_reason=item.get("revocation_reason"),
            ir_dict=item.get("ir_dict"),
            template_text=item.get("template_text"),
            template_slots=item.get("template_slots") or [],
        )
        if proc.template_text and proc.template_slots:
            from semantic_harness.compiler.slot_extractor import ParameterTemplate, SlotSpec
            tpl = ParameterTemplate(
                procedure_id=proc.intent_hash,
                template_text=proc.template_text,
                slots=[SlotSpec(**s) for s in proc.template_slots],
            )
            self._slot_extractor.register(tpl)
        return proc

    def _sync_from_storage(self) -> int:
        """Sync local memory cache from the underlying storage backend."""
        if not self.storage:
            return 0
        with self._lock:
            stored = self.storage.list_procedures()
            count = 0
            for item in stored.values():
                proc = self._dict_to_proc(item)
                self._cache[proc.intent_hash] = proc
                if self.enable_fuzzy_search:
                    self._vector_index.add(key=proc.intent_hash, intent_text=proc.intent_text, procedure=proc.trajectory, metadata={"proc": proc})
                count += 1
            return count

    @staticmethod
    def _hash_intent(intent: str) -> str:
        """Normalize and hash an intent string."""
        normalized = intent.strip().lower()
        return hashlib.sha256(normalized.encode()).hexdigest()[:16]

    def compile(
        self,
        intent: str,
        trajectory: Any,
        parameters: dict[str, Any] | None = None,
        schema_fingerprint: str | None = None,
        tool_signatures: dict[str, str] | None = None,
        env_keys: list[str] | None = None,
        tenant_id: str = "__default__",
        required_permissions: list[str] | None = None,
        environment_fingerprint: str | None = None,
        side_effect_class: str = "pure",
        embedding: Sequence[float] | None = None,
        confidence: float = 1.0,
        min_confidence: float = 0.8,
        min_success_count: int = 3,
    ) -> CompiledProcedure:
        """
        Compile an execution trajectory into procedural memory with explicit safety invariants.

        Args:
            intent: Natural language task or goal description.
            trajectory: Sequence of tool actions, code blocks, or structured output.
            parameters: Extracted variables allowing parameterized replay.
            schema_fingerprint: Deterministic hash of target Pydantic schema or type.
            tool_signatures: Map of {tool_name: version_or_signature} required.
            env_keys: Specific environment variables or packages needed.
            tenant_id: Owning tenant identifier (strictly isolates lookup).
            required_permissions: List of fine-grained permissions required for execution.
            environment_fingerprint: Hash of target runtime environment.
            side_effect_class: Side-effect category (pure, read, idempotent_write, non_idempotent_write, irreversible).
            embedding: Optional precomputed vector embedding.
            confidence: Initial confidence score.
            min_confidence: Threshold required before procedure is marked reliable.
            min_success_count: Minimum successful runs before auto-reuse is allowed.
        """
        h = self._hash_intent(intent)
        normalized_intent = intent.strip().lower()

        preconditions = ProcedurePrecondition(
            schema_fingerprint=schema_fingerprint,
            tool_signatures=tool_signatures or {},
            env_keys=env_keys or [],
            tenant_id=tenant_id,
            required_permissions=required_permissions or [],
            environment_fingerprint=environment_fingerprint,
            side_effect_class=side_effect_class,
            min_confidence=min_confidence,
            min_success_count=min_success_count,
        )

        proc = CompiledProcedure(
            intent_hash=h,
            intent_text=normalized_intent,
            trajectory=trajectory,
            tenant_id=tenant_id,
            parameters=parameters or {},
            preconditions=preconditions,
        )

        with self._lock:
            self._cache[h] = proc

            if self.enable_fuzzy_search:
                self._vector_index.add(
                    key=h,
                    intent_text=normalized_intent,
                    procedure=trajectory,
                    vector=embedding,
                    confidence=confidence,
                )

            if self.storage:
                self.storage.save_procedure(h, self._proc_to_dict(proc))
            elif self.persist_path:
                self.save(self.persist_path)

        return proc

    def cache(
        self,
        intent: str,
        procedure: Any,
        embedding: Sequence[float] | None = None,
        confidence: float = 1.0,
        schema_fingerprint: str | None = None,
        tool_signatures: dict[str, str] | None = None,
        env_keys: list[str] | None = None,
        tenant_id: str = "__default__",
        required_permissions: list[str] | None = None,
        environment_fingerprint: str | None = None,
        side_effect_class: str = "pure",
    ) -> CompiledProcedure:
        """Backward-compatible cache method delegating to compile()."""
        return self.compile(
            intent=intent,
            trajectory=procedure,
            embedding=embedding,
            confidence=confidence,
            schema_fingerprint=schema_fingerprint,
            tool_signatures=tool_signatures,
            env_keys=env_keys,
            tenant_id=tenant_id,
            required_permissions=required_permissions,
            environment_fingerprint=environment_fingerprint,
            side_effect_class=side_effect_class,
        )

    def explain_lookup(
        self,
        intent: str,
        schema_fingerprint: str | None = None,
        tool_signatures: dict[str, str] | None = None,
        available_env: dict[str, Any] | None = None,
        tenant_id: str | None = None,
        caller_permissions: set[str] | list[str] | None = None,
        environment_fingerprint: str | None = None,
        embedding: Sequence[float] | None = None,
        similarity_threshold: float = 0.5,
        require_reliable: bool = True,
        fail_closed: bool = True,
        principal_id: str | None = None,
        policy_engine: Any = None,
    ) -> tuple[CompiledProcedure | None, ReuseExplanation]:
        """
        Look up a procedure with an explainable audit trace detailing why it was reused or rejected.
        Enforces tenant isolation, revocation checks, and fail-closed precondition contracts.
        """
        h = self._hash_intent(intent)
        candidate: CompiledProcedure | None = None
        sim_score = 1.0
        matched_intent = None
        extracted_params: dict[str, Any] = {}

        with self._lock:
            candidate = self._cache.get(h)
            if candidate:
                matched_intent = candidate.intent_text
            else:
                slot_match = self._slot_extractor.match(intent)
                if slot_match is not None:
                    tpl, extracted_params = slot_match
                    candidate = self._cache.get(tpl.procedure_id)
                    if candidate:
                        sim_score = 0.99
                        matched_intent = candidate.intent_text

            if not candidate and self.enable_fuzzy_search and len(self._vector_index) > 0:
                query = embedding if embedding is not None else intent
                matches = self._vector_index.search(
                    query=query,
                    top_k=1,
                    min_similarity=similarity_threshold,
                )
                if matches:
                    top_match = matches[0]
                    candidate = self._cache.get(top_match.key)
                    if candidate:
                        sim_score = top_match.similarity
                        matched_intent = candidate.intent_text

        if not candidate:
            explanation = ReuseExplanation(
                status=ReuseStatus.CACHE_MISS,
                intent=intent,
                rejection_reason="No matching procedure found in cache or vector index.",
            )
            return None, explanation

        # 1. Revocation check (guarantees stale cache cannot re-execute revoked procedures)
        if candidate.revoked:
            explanation = ReuseExplanation(
                status=ReuseStatus.REVOKED,
                intent=intent,
                procedure_id=candidate.intent_hash,
                similarity_score=sim_score,
                matched_intent=matched_intent,
                confidence=candidate.confidence,
                rejection_reason=f"Procedure has been revoked: {candidate.revocation_reason or 'administratively revoked'}",
            )
            return None, explanation

        # 2. Strict Tenant Boundary Isolation (SH-003)
        if candidate.tenant_id and candidate.tenant_id != "__default__":
            if not tenant_id:
                if fail_closed:
                    explanation = ReuseExplanation(
                        status=ReuseStatus.TENANT_MISMATCH,
                        intent=intent,
                        procedure_id=candidate.intent_hash,
                        similarity_score=sim_score,
                        matched_intent=matched_intent,
                        confidence=candidate.confidence,
                        rejection_reason=f"Missing tenant context: procedure belongs to tenant '{candidate.tenant_id}'",
                    )
                    return None, explanation
            elif tenant_id != candidate.tenant_id:
                explanation = ReuseExplanation(
                    status=ReuseStatus.TENANT_MISMATCH,
                    intent=intent,
                    procedure_id=candidate.intent_hash,
                    similarity_score=sim_score,
                    matched_intent=matched_intent,
                    confidence=candidate.confidence,
                    rejection_reason=f"Cross-tenant access denied: procedure belongs to '{candidate.tenant_id}', caller is '{tenant_id}'",
                )
                return None, explanation

        # 3. Reliability check
        if require_reliable and not candidate.is_reliable:
            explanation = ReuseExplanation(
                status=ReuseStatus.UNRELIABLE,
                intent=intent,
                procedure_id=candidate.intent_hash,
                similarity_score=sim_score,
                matched_intent=matched_intent,
                confidence=candidate.confidence,
                rejection_reason=f"Procedure has not reached reliability threshold (successes={candidate.success_count}/{candidate.preconditions.min_success_count}, confidence={candidate.confidence:.2f}).",
            )
            return None, explanation

        # 4. Precondition / Environment invariant check (Fail-Closed SH-002)
        valid_preconds, precond_error = candidate.preconditions.matches(
            schema_fingerprint=schema_fingerprint,
            tool_signatures=tool_signatures,
            available_env=available_env,
            tenant_id=tenant_id,
            caller_permissions=caller_permissions,
            environment_fingerprint=environment_fingerprint,
            fail_closed=fail_closed,
        )
        if not valid_preconds:
            status = ReuseStatus.ENVIRONMENT_MISMATCH
            err_lower = (precond_error or "").lower()
            if "schema" in err_lower:
                status = ReuseStatus.SCHEMA_MISMATCH
            elif "tool" in err_lower:
                status = ReuseStatus.TOOL_VERSION_MISMATCH
            elif "tenant" in err_lower:
                status = ReuseStatus.TENANT_MISMATCH
            elif "permission" in err_lower:
                status = ReuseStatus.PERMISSION_DENIED
            elif "side-effect" in err_lower:
                status = ReuseStatus.SIDE_EFFECT_DENIED
            elif "environment" in err_lower or "dependency" in err_lower:
                status = ReuseStatus.ENVIRONMENT_MISMATCH
            elif "missing" in err_lower:
                status = ReuseStatus.MISSING_REQUIRED_CONTEXT

            explanation = ReuseExplanation(
                status=status,
                intent=intent,
                procedure_id=candidate.intent_hash,
                similarity_score=sim_score,
                matched_intent=matched_intent,
                confidence=candidate.confidence,
                rejection_reason=precond_error,
            )
            return None, explanation

        # 5. Deterministic Policy Engine Authorization (SH-011)
        active_engine = policy_engine or getattr(self, "policy_engine", None)
        if active_engine is not None:
            from semantic_harness.security.policy import PolicyRequest
            p_req = PolicyRequest(
                principal_id=principal_id or "anonymous",
                action="procedure:execute",
                resource=candidate.intent_hash,
                tenant_id=tenant_id or candidate.tenant_id or "__default__",
                context={
                    "intent": intent,
                    "side_effect": candidate.side_effect_class,
                    "permissions": list(caller_permissions or []),
                    "confidence": candidate.confidence,
                },
            )
            eval_res = active_engine.evaluate_safe(p_req)
            if not eval_res.is_allowed:
                reason = eval_res.reasons[0] if eval_res.reasons else "Access denied by policy engine"
                explanation = ReuseExplanation(
                    status=ReuseStatus.PERMISSION_DENIED,
                    intent=intent,
                    procedure_id=candidate.intent_hash,
                    similarity_score=sim_score,
                    matched_intent=matched_intent,
                    confidence=candidate.confidence,
                    rejection_reason=f"Policy authorization denied: {reason}",
                )
                return None, explanation

        # Reused successfully
        candidate.last_used = time.time()
        candidate.similarity = sim_score
        explanation = ReuseExplanation(
            status=ReuseStatus.REUSED,
            intent=intent,
            procedure_id=candidate.intent_hash,
            similarity_score=sim_score,
            matched_intent=matched_intent,
            confidence=candidate.confidence,
            extracted_params=extracted_params or dict(candidate.parameters),
            reasons=[
                "Exact, parameterized template, or semantic intent match",
                "Reliability thresholds satisfied",
                "Preconditions, tool signatures, and schema invariants validated",
            ],
        )
        return candidate, explanation

    def lookup(
        self,
        intent: str,
        embedding: Sequence[float] | None = None,
        similarity_threshold: float = 0.5,
        schema_fingerprint: str | None = None,
        tool_signatures: dict[str, str] | None = None,
        available_env: dict[str, Any] | None = None,
        tenant_id: str | None = None,
        caller_permissions: set[str] | list[str] | None = None,
        environment_fingerprint: str | None = None,
        require_reliable: bool = False,
        fail_closed: bool = True,
        principal_id: str | None = None,
        policy_engine: Any = None,
    ) -> CompiledProcedure | None:
        """
        Look up a cached procedure by exact hash or approximate TurboQuant vector similarity.
        """
        proc, _ = self.explain_lookup(
            intent=intent,
            schema_fingerprint=schema_fingerprint,
            tool_signatures=tool_signatures,
            available_env=available_env,
            tenant_id=tenant_id,
            caller_permissions=caller_permissions,
            environment_fingerprint=environment_fingerprint,
            embedding=embedding,
            similarity_threshold=similarity_threshold,
            require_reliable=require_reliable,
            fail_closed=fail_closed,
            principal_id=principal_id,
            policy_engine=policy_engine,
        )
        return proc

    def compile_ir(
        self,
        intent: str,
        ir: Any,
        inputs: dict[str, Any] | None = None,
        schema_fingerprint: str | None = None,
        tool_signatures: dict[str, str] | None = None,
        env_keys: list[str] | None = None,
        tenant_id: str | None = None,
        min_confidence: float = 0.8,
        min_success_count: int = 1,
    ) -> CompiledProcedure:
        """Compile and register a typed ProcedureIR along with an induced NL parameter template."""
        from dataclasses import asdict
        ir_dict = ir.to_dict() if hasattr(ir, "to_dict") else dict(ir)
        resolved_tenant = tenant_id or getattr(ir, "owner_tenant", "__default__")
        side_effect = ir.side_effect.value if hasattr(ir, "side_effect") else "pure"
        req_perms = list(getattr(getattr(ir, "preconditions", None), "required_permissions", []) or [])

        proc = self.compile(
            intent=intent,
            trajectory=ir_dict,
            parameters=inputs or {},
            schema_fingerprint=schema_fingerprint,
            tool_signatures=tool_signatures,
            env_keys=env_keys,
            tenant_id=resolved_tenant,
            required_permissions=req_perms,
            side_effect_class=side_effect,
            min_confidence=min_confidence,
            min_success_count=min_success_count,
        )
        with self._lock:
            proc.ir_dict = ir_dict
            if inputs:
                tpl = self._slot_extractor.induce_template(
                    procedure_id=proc.intent_hash,
                    intent_text=intent,
                    inputs=inputs,
                )
                if tpl.slots:
                    proc.template_text = tpl.template_text
                    proc.template_slots = [asdict(s) for s in tpl.slots]
            if self.storage:
                self.storage.save_procedure(proc.intent_hash, self._proc_to_dict(proc))
            elif self.persist_path:
                self.save(self.persist_path)
        return proc

    def execute_reused(
        self,
        candidate: CompiledProcedure,
        inputs: dict[str, Any] | None = None,
        tool_dispatcher: Any = None,
        compiler: Any = None,
    ) -> Any:
        """Execute a reused CompiledProcedure (runs ProcedureIR if compiled, else returns trajectory)."""
        if candidate.ir_dict is not None:
            from semantic_harness.compiler.trace_compiler import TrajectoryCompiler
            from semantic_harness.core.ir import ProcedureIR

            ir = ProcedureIR.from_dict(candidate.ir_dict)
            comp = compiler or TrajectoryCompiler()
            resolved_inputs = dict(candidate.parameters or {})
            if inputs:
                resolved_inputs.update(inputs)
            return comp.execute_plan(
                ir=ir,
                inputs=resolved_inputs,
                tool_dispatcher=tool_dispatcher,
            )
        return candidate.trajectory

    def promote(self, intent_or_hash: str, min_successes: int = 3) -> bool:
        """Promote a cached procedure to reliable/active status and clear non-admin suspension."""
        with self._lock:
            proc = self._cache.get(intent_or_hash) or self._cache.get(self._hash_intent(intent_or_hash))
            if not proc or proc.revoked:
                return False
            if proc.success_count < max(min_successes, proc.preconditions.min_success_count):
                proc.success_count = max(min_successes, proc.preconditions.min_success_count)
            if proc.ir_dict is not None:
                proc.ir_dict["lifecycle"] = "active"
            if self.storage:
                self.storage.save_procedure(proc.intent_hash, self._proc_to_dict(proc))
            elif self.persist_path:
                self.save(self.persist_path)
            return True

    def delete(self, intent_or_hash: str) -> bool:
        """Delete a procedure from memory, vector index, and storage backend."""
        with self._lock:
            h = intent_or_hash if intent_or_hash in self._cache else self._hash_intent(intent_or_hash)
            existed = h in self._cache
            self._cache.pop(h, None)
            if self.enable_fuzzy_search:
                self._vector_index.remove(h)
            if self.storage:
                self.storage.delete_procedure(h)
            elif self.persist_path and existed:
                self.save(self.persist_path)
            return existed

    def revoke(self, intent_or_hash: str, reason: str = "") -> bool:
        """Revoke a compiled procedure by intent or hash, guaranteeing no subsequent reuse (SH-009)."""
        with self._lock:
            # Check if intent_or_hash is directly in cache
            proc = self._cache.get(intent_or_hash)
            if not proc:
                h = self._hash_intent(intent_or_hash)
                proc = self._cache.get(h)
            if proc:
                proc.revoked = True
                proc.revocation_reason = reason or "Administrative revocation"
                if self.storage:
                    self.storage.save_procedure(proc.intent_hash, self._proc_to_dict(proc))
                return True
            return False

    def record_success(self, intent: str) -> None:
        """Record that a cached procedure succeeded."""
        with self._lock:
            h = self._hash_intent(intent)
            if h in self._cache:
                self._cache[h].success_count += 1
                if self.storage:
                    self.storage.save_procedure(h, self._proc_to_dict(self._cache[h]))
                elif self.persist_path:
                    self.save(self.persist_path)

    def record_failure(self, intent: str) -> None:
        """Record that a cached procedure failed. Auto-invalidate if unreliable."""
        with self._lock:
            h = self._hash_intent(intent)
            if h in self._cache:
                self._cache[h].failure_count += 1
                # Auto-invalidate if confidence drops below 50%
                if self._cache[h].confidence < 0.5 and self._cache[h].failure_count >= 3:
                    del self._cache[h]
                    if self.enable_fuzzy_search:
                        self._vector_index.remove(h)
                    if self.storage:
                        self.storage.delete_procedure(h)
                else:
                    if self.storage:
                        self.storage.save_procedure(h, self._proc_to_dict(self._cache[h]))
                if self.persist_path:
                    self.save(self.persist_path)

    def save(self, filepath: str | None = None) -> None:
        """Serialize all compiled procedures (including tenant, security, IR, and templates) to disk."""
        target = filepath or self.persist_path
        if not target:
            raise ValueError("No filepath specified and persist_path is not set.")

        with self._lock:
            data = [self._proc_to_dict(proc) for proc in self._cache.values()]

            dirname = os.path.dirname(os.path.abspath(target))
            if dirname:
                os.makedirs(dirname, exist_ok=True)
            tmp_target = f"{target}.tmp"
            with open(tmp_target, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp_target, target)

    def load(self, filepath: str | None = None) -> int:
        """Load compiled procedures from disk (JSON). Returns number of procedures loaded."""
        target = filepath or self.persist_path
        if not target or not os.path.exists(target):
            return 0

        with self._lock:
            with open(target, "r", encoding="utf-8") as f:
                data = json.load(f)

            loaded_count = 0
            for item in data:
                proc = self._dict_to_proc(item)
                self._cache[proc.intent_hash] = proc
                if self.enable_fuzzy_search:
                    self._vector_index.add(
                        key=proc.intent_hash,
                        intent_text=proc.intent_text,
                        procedure=proc.trajectory,
                        confidence=proc.confidence if proc.confidence > 0 else 1.0,
                    )
                loaded_count += 1
            return loaded_count

    def get_all(self) -> list[CachedProcedure]:
        """List all cached procedures."""
        with self._lock:
            return list(self._cache.values())

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._cache)

    def to_mermaid(self, title: str = "Semantic Procedural Memory Graph") -> str:
        """Render current procedural memory graph as a Mermaid diagram."""
        from semantic_harness.visualization.graph import ProceduralGraphVisualizer
        return ProceduralGraphVisualizer.to_mermaid(self.get_all(), title=title)

    def to_interactive_html(
        self,
        title: str = "Semantic Procedural Memory Knowledge Graph",
        height: str = "600px",
    ) -> str:
        """Render current procedural memory graph as an interactive HTML page."""
        from semantic_harness.visualization.graph import ProceduralGraphVisualizer
        return ProceduralGraphVisualizer.to_interactive_html(
            self.get_all(), title=title, height=height
        )


# Canonical research alias for 100% nomenclature consistency
SemanticProceduralMemory = ProceduralMemory

