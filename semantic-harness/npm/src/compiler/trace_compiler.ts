import {
  computeProcedureDigest,
  type ProcedureIR,
  type ProcedureStep,
  type SideEffectClass,
} from "../core/ir.js";

export interface TraceStep {
  id: string;
  toolName?: string;
  toolArgs?: Record<string, unknown>;
  output?: unknown;
  sideEffect?: SideEffectClass;
}

export interface AgentTrace {
  traceId: string;
  taskIntent: string;
  inputs: Record<string, unknown>;
  steps: TraceStep[];
  finalOutput: unknown;
  tenantId?: string;
}

export interface ParameterTemplate {
  procedureId: string;
  templateText: string;
  slotNames: string[];
  regex: RegExp;
}

export class SlotExtractor {
  private templates = new Map<string, ParameterTemplate>();

  public induceTemplate(
    procedureId: string,
    intentText: string,
    inputs: Record<string, unknown>
  ): ParameterTemplate {
    let working = intentText.trim();
    const slotNames: string[] = [];

    const sorted = Object.entries(inputs).sort(
      (a, b) => String(b[1]).length - String(a[1]).length
    );

    for (const [k, v] of sorted) {
      const valStr = String(v ?? "").trim();
      if (!valStr) continue;
      const escaped = valStr.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const re = new RegExp(escaped, "i");
      if (re.test(working)) {
        working = working.replace(re, `\${${k}}`);
        slotNames.push(k);
      }
    }

    const parts = working.split(/(\$\{[a-zA-Z0-9_]+\})/);
    const regexParts: string[] = ["^\\s*"];
    for (let i = 0; i < parts.length; i++) {
      const part = parts[i];
      if (!part) continue;
      const m = /^\$\{([a-zA-Z0-9_]+)\}$/.exec(part);
      if (m) {
        const hasTrailing = parts.slice(i + 1).some((p) => p.length > 0);
        regexParts.push(`(?<${m[1]}>${hasTrailing ? ".+?" : ".+"})`);
      } else {
        regexParts.push(part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s+"));
      }
    }
    regexParts.push("\\s*$");

    const tpl: ParameterTemplate = {
      procedureId,
      templateText: working,
      slotNames,
      regex: new RegExp(regexParts.join(""), "is"),
    };
    this.templates.set(procedureId, tpl);
    return tpl;
  }

  public match(query: string): { template: ParameterTemplate; params: Record<string, string> } | undefined {
    for (const tpl of this.templates.values()) {
      if (tpl.slotNames.length === 0) continue;
      const m = tpl.regex.exec(query.trim());
      if (m?.groups) {
        return { template: tpl, params: { ...m.groups } };
      }
    }
    return undefined;
  }
}

export class TrajectoryCompiler {
  public readonly slotExtractor = new SlotExtractor();

  private induceArgs(val: unknown, inputs: Record<string, unknown>): unknown {
    if (typeof val === "string") {
      let out = val;
      for (const [k, v] of Object.entries(inputs)) {
        const vs = String(v);
        if (vs && out.includes(vs)) {
          out = out.replaceAll(vs, `\${${k}}`);
        }
      }
      return out;
    }
    if (Array.isArray(val)) return val.map((item) => this.induceArgs(item, inputs));
    if (val && typeof val === "object") {
      const res: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(val as Record<string, unknown>)) {
        res[k] = this.induceArgs(v, inputs);
      }
      return res;
    }
    return val;
  }

  public compile(trace: AgentTrace, procedureId?: string): ProcedureIR {
    const pid = procedureId || `proc_${trace.taskIntent.trim().toLowerCase().replace(/\s+/g, "_")}`;
    const steps: ProcedureStep[] = trace.steps.map((s, idx) => ({
      id: s.id || `step_${idx}`,
      toolRef: s.toolName,
      argsTemplate: this.induceArgs(s.toolArgs || {}, trace.inputs) as Record<string, unknown>,
      sideEffect: s.sideEffect || "pure",
      outputKey: `step_${idx}_out`,
    }));

    const base: Omit<ProcedureIR, "artifactDigest"> = {
      apiVersion: "semantic-harness/v1",
      procedureId: pid,
      version: "1.0.0",
      ownerTenant: trace.tenantId || "__default__",
      parameters: Object.keys(trace.inputs).sort(),
      steps,
      lifecycle: "compiled",
      sideEffect: steps.some((s) => s.sideEffect === "irreversible")
        ? "irreversible"
        : steps.some((s) => s.sideEffect === "non_idempotent_write")
        ? "non_idempotent_write"
        : steps.some((s) => s.sideEffect === "read")
        ? "read"
        : "pure",
    };
    const ir: ProcedureIR = { ...base, artifactDigest: computeProcedureDigest(base) };
    if (trace.taskIntent && Object.keys(trace.inputs).length > 0) {
      this.slotExtractor.induceTemplate(pid, trace.taskIntent, trace.inputs);
    }
    return ir;
  }

  public async executePlan(
    ir: ProcedureIR,
    inputs: Record<string, unknown>,
    toolDispatcher: (toolName: string, args: Record<string, unknown>) => Promise<unknown> | unknown
  ): Promise<unknown> {
    let lastResult: unknown = undefined;
    for (const step of ir.steps) {
      if (!step.toolRef) continue;
      const resolved = this.resolveTemplate(step.argsTemplate || {}, inputs) as Record<string, unknown>;
      lastResult = await toolDispatcher(step.toolRef, resolved);
    }
    return lastResult;
  }

  private resolveTemplate(tpl: unknown, scope: Record<string, unknown>): unknown {
    if (typeof tpl === "string") {
      const exact = /^\$\{([a-zA-Z0-9_]+)\}$/.exec(tpl);
      if (exact && exact[1] && exact[1] in scope) return scope[exact[1]];
      let out = tpl;
      for (const [k, v] of Object.entries(scope)) {
        out = out.replaceAll(`\${${k}}`, String(v));
      }
      return out;
    }
    if (Array.isArray(tpl)) return tpl.map((item) => this.resolveTemplate(item, scope));
    if (tpl && typeof tpl === "object") {
      const res: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(tpl as Record<string, unknown>)) {
        res[k] = this.resolveTemplate(v, scope);
      }
      return res;
    }
    return tpl;
  }
}
