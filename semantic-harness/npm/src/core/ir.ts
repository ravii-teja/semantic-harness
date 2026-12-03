import { createHash } from "node:crypto";

export type SideEffectClass =
  | "pure"
  | "read"
  | "idempotent_write"
  | "non_idempotent_write"
  | "irreversible";

export type ProcedureLifecycle =
  | "observed"
  | "candidate"
  | "compiled"
  | "tested"
  | "verified"
  | "shadow"
  | "active"
  | "suspended"
  | "revoked";

export interface ProcedureStep {
  id: string;
  toolRef?: string | undefined;
  argsTemplate?: Record<string, unknown> | undefined;
  sideEffect: SideEffectClass;
  outputKey?: string | undefined;
}

export interface ProcedureIR {
  apiVersion: "semantic-harness/v1";
  procedureId: string;
  version: string;
  artifactDigest: string;
  ownerTenant: string;
  parameters: string[];
  steps: ProcedureStep[];
  lifecycle: ProcedureLifecycle;
  sideEffect: SideEffectClass;
}

export function allowsAutomatedReuse(sideEffect: SideEffectClass): boolean {
  return sideEffect === "pure" || sideEffect === "read";
}

export function computeProcedureDigest(ir: Omit<ProcedureIR, "artifactDigest">): string {
  const canonical = JSON.stringify(ir, Object.keys(ir).sort());
  return `sha256:${createHash("sha256").update(canonical).digest("hex")}`;
}
