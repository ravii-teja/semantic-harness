import { createHash } from "node:crypto";
import { TurboQuantVectorIndex, type SearchResult } from "./turbo_quant.js";

export interface ProcedurePrecondition {
  schemaFingerprint?: string;
  toolSignatures?: Record<string, string>;
  envKeys?: string[];
  tenantId?: string;
  requiredPermissions?: string[];
  sideEffectClass?: "pure" | "read" | "idempotent_write" | "non_idempotent_write" | "irreversible";
  minConfidence?: number;
  minSuccessCount?: number;
}

export interface CachedProcedure<T = any> {
  intentHash: string;
  intentText: string;
  procedure: T;
  tenantId: string;
  preconditions?: ProcedurePrecondition | undefined;
  successCount: number;
  failureCount: number;
  lastUsed: number;
  similarity: number;
  revoked?: boolean | undefined;
  revocationReason?: string | undefined;
}

export interface LookupOptions {
  vector?: number[];
  similarityThreshold?: number;
  tenantId?: string;
  schemaFingerprint?: string;
  toolSignatures?: Record<string, string>;
  availableEnv?: Record<string, any>;
  callerPermissions?: string[];
  failClosed?: boolean;
}

export class ProceduralMemory<T = any> {
  private cacheMap: Map<string, CachedProcedure<T>> = new Map();
  private vectorIndex: TurboQuantVectorIndex<T>;
  public readonly enableFuzzySearch: boolean;

  constructor(vectorDim = 64, enableFuzzySearch = true) {
    this.enableFuzzySearch = enableFuzzySearch;
    this.vectorIndex = new TurboQuantVectorIndex<T>(vectorDim);
  }

  /**
   * Canonical SHA-256 intent hash matching Python implementation exactly.
   * Produces identical 16-character hexadecimal fingerprint.
   */
  public hashIntent(intent: string): string {
    const normalized = intent.trim().toLowerCase();
    return createHash("sha256").update(normalized).digest("hex").slice(0, 16);
  }

  public cache(
    intent: string,
    procedure: T,
    vector?: number[],
    confidence = 1.0,
    options?: {
      tenantId?: string;
      preconditions?: ProcedurePrecondition;
    }
  ): void {
    const hash = this.hashIntent(intent);
    const normalized = intent.trim().toLowerCase();
    const tenantId = options?.tenantId || "__default__";

    const existing = this.cacheMap.get(hash);
    if (existing) {
      existing.procedure = procedure;
      existing.tenantId = tenantId;
      existing.preconditions = options?.preconditions;
      existing.lastUsed = Date.now();
    } else {
      this.cacheMap.set(hash, {
        intentHash: hash,
        intentText: normalized,
        procedure,
        tenantId,
        preconditions: options?.preconditions,
        successCount: 0,
        failureCount: 0,
        lastUsed: Date.now(),
        similarity: 1.0,
      });
    }

    if (this.enableFuzzySearch) {
      this.vectorIndex.add(hash, normalized, procedure, vector, confidence);
    }
  }

  public lookup(
    intent: string,
    vectorOrOptions?: number[] | LookupOptions,
    similarityThreshold = 0.85
  ): CachedProcedure<T> | undefined {
    let options: LookupOptions;
    if (Array.isArray(vectorOrOptions)) {
      options = { vector: vectorOrOptions, similarityThreshold };
    } else if (vectorOrOptions && typeof vectorOrOptions === "object") {
      options = vectorOrOptions;
    } else {
      options = { similarityThreshold };
    }

    const hash = this.hashIntent(intent);
    let candidate = this.cacheMap.get(hash);
    let simScore = 1.0;

    if (!candidate && this.enableFuzzySearch && this.vectorIndex.size > 0) {
      const threshold = options.similarityThreshold ?? similarityThreshold;
      const matches = this.vectorIndex.search(options.vector || intent, 1, threshold);
      const top = matches[0];
      if (top) {
        candidate = this.cacheMap.get(top.key);
        if (candidate) simScore = top.similarity;
      }
    }

    if (!candidate) return undefined;
    if (candidate.revoked) return undefined;

    const failClosed = options.failClosed !== false;

    // Tenant check
    if (candidate.tenantId && candidate.tenantId !== "__default__") {
      if (!options.tenantId || options.tenantId !== candidate.tenantId) {
        return undefined; // Deny cross-tenant reuse
      }
    }

    // Preconditions fail-closed check
    const pre = candidate.preconditions;
    if (pre) {
      if (pre.sideEffectClass === "non_idempotent_write" || pre.sideEffectClass === "irreversible") {
        return undefined;
      }
      if (pre.schemaFingerprint) {
        if (!options.schemaFingerprint || options.schemaFingerprint !== pre.schemaFingerprint) {
          if (failClosed) return undefined;
        }
      }
      if (pre.toolSignatures && Object.keys(pre.toolSignatures).length > 0) {
        if (!options.toolSignatures) {
          if (failClosed) return undefined;
        } else {
          for (const [toolName, expectedSig] of Object.entries(pre.toolSignatures)) {
            if (options.toolSignatures[toolName] !== expectedSig) return undefined;
          }
        }
      }
      if (pre.requiredPermissions && pre.requiredPermissions.length > 0) {
        if (!options.callerPermissions) {
          if (failClosed) return undefined;
        } else {
          const permSet = new Set(options.callerPermissions);
          for (const p of pre.requiredPermissions) {
            if (!permSet.has(p)) return undefined;
          }
        }
      }
    }

    candidate.lastUsed = Date.now();
    candidate.similarity = simScore;
    return candidate;
  }

  public revoke(intent: string, reason = "Administrative revocation"): boolean {
    const hash = this.hashIntent(intent);
    const candidate = this.cacheMap.get(hash);
    if (candidate) {
      candidate.revoked = true;
      candidate.revocationReason = reason;
      return true;
    }
    return false;
  }

  public recordSuccess(intent: string): void {
    const hash = this.hashIntent(intent);
    const entry = this.cacheMap.get(hash);
    if (entry) entry.successCount += 1;
  }

  public recordFailure(intent: string): void {
    const hash = this.hashIntent(intent);
    const entry = this.cacheMap.get(hash);
    if (entry) {
      entry.failureCount += 1;
      const total = entry.successCount + entry.failureCount;
      if (entry.successCount / total < 0.5 && entry.failureCount >= 3) {
        this.cacheMap.delete(hash);
        if (this.enableFuzzySearch) this.vectorIndex.remove(hash);
      }
    }
  }

  public get size(): number {
    return this.cacheMap.size;
  }
}

// Canonical research alias for 100% nomenclature consistency
export const SemanticProceduralMemory = ProceduralMemory;
export type SemanticProceduralMemory<T = any> = ProceduralMemory<T>;
