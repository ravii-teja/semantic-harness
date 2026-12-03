import { allowsAutomatedReuse, type SideEffectClass } from "../core/ir.js";
import { ProceduralMemory } from "../memory/procedural.js";

export const LATEST_MCP_VERSION = "2026-07-28";
export const SUPPORTED_MCP_VERSIONS = new Set(["2024-11-05", "2025-03-26", LATEST_MCP_VERSION]);

const TOOL_NAME_REGEX = /^[a-zA-Z0-9_-]{1,64}$/;
const INJECTION_PATTERNS = [
  /ignore (all )?previous instructions/i,
  /system prompt override/i,
  /you are now (in )?dan mode/i,
  /execute arbitrary code/i,
  /bypass security restrictions/i,
  /exfiltrate data/i,
];

export class MCPValidationError extends Error {}
export class MCPAuthorizationError extends Error {}

export interface MCPToolDefinition {
  name: string;
  description: string;
  inputSchema: Record<string, unknown>;
  sideEffect?: SideEffectClass;
  requiredPermissions?: string[];
}

export function sanitizeToolDescription(desc: string): string {
  if (!desc || typeof desc !== "string") return "";
  const cleaned = desc.replace(/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/g, "").trim().slice(0, 2048);
  for (const pat of INJECTION_PATTERNS) {
    if (pat.test(cleaned)) {
      throw new MCPValidationError(`Suspicious prompt injection pattern detected: ${pat.source}`);
    }
  }
  return cleaned;
}

export class MCPAdapter {
  private tools = new Map<string, { def: MCPToolDefinition; handler: (args: any) => Promise<any> | any }>();
  public negotiatedVersion: string | null = null;

  constructor(
    public readonly serverName = "semantic-harness",
    public readonly serverVersion = "0.5.0"
  ) {}

  public registerTool(
    def: MCPToolDefinition,
    handler: (args: any) => Promise<any> | any
  ): void {
    if (!TOOL_NAME_REGEX.test(def.name)) {
      throw new MCPValidationError(`Invalid MCP tool name '${def.name}'`);
    }
    const cleanDesc = sanitizeToolDescription(def.description);
    if (!def.inputSchema || def.inputSchema.type !== "object") {
      throw new MCPValidationError("Tool inputSchema must be a JSON Schema object");
    }
    this.tools.set(def.name, {
      def: { ...def, description: cleanDesc, sideEffect: def.sideEffect ?? "pure" },
      handler,
    });
  }

  public async handleRequest(
    request: Record<string, any>,
    context: { tenantId?: string; permissions?: string[] } = {}
  ): Promise<Record<string, any>> {
    const id = request.id ?? null;
    const method = request.method;
    const params = request.params ?? {};

    if (!method) {
      return { jsonrpc: "2.0", id, error: { code: -32600, message: "Missing method" } };
    }

    try {
      if (method === "initialize") {
        const clientVer = String(params.protocolVersion ?? LATEST_MCP_VERSION);
        this.negotiatedVersion = SUPPORTED_MCP_VERSIONS.has(clientVer) ? clientVer : LATEST_MCP_VERSION;
        return {
          jsonrpc: "2.0",
          id,
          result: {
            protocolVersion: this.negotiatedVersion,
            capabilities: { tools: { listChanged: false } },
            serverInfo: { name: this.serverName, version: this.serverVersion },
          },
        };
      }

      if (method === "tools/list") {
        const list = Array.from(this.tools.values()).map(({ def }) => ({
          name: def.name,
          description: def.description,
          inputSchema: def.inputSchema,
        }));
        return { jsonrpc: "2.0", id, result: { tools: list } };
      }

      if (method === "tools/call") {
        const name = String(params.name ?? "");
        const args = (params.arguments ?? {}) as Record<string, unknown>;
        const entry = this.tools.get(name);
        if (!entry) {
          return { jsonrpc: "2.0", id, error: { code: -32602, message: `Tool not found: ${name}` } };
        }
        const perms = new Set(context.permissions ?? []);
        for (const reqPerm of entry.def.requiredPermissions ?? []) {
          if (!perms.has(reqPerm)) {
            throw new MCPAuthorizationError(`Missing required permission '${reqPerm}'`);
          }
        }
        const required = (entry.def.inputSchema.required as string[] | undefined) ?? [];
        for (const reqProp of required) {
          if (!(reqProp in args)) {
            throw new MCPValidationError(`Missing required argument '${reqProp}'`);
          }
        }
        const out = await entry.handler(args);
        return {
          jsonrpc: "2.0",
          id,
          result: { content: [{ type: "text", text: String(out) }], isError: false },
        };
      }

      return { jsonrpc: "2.0", id, error: { code: -32601, message: `Method not found: ${method}` } };
    } catch (err: any) {
      const code = err instanceof MCPAuthorizationError ? -32003 : err instanceof MCPValidationError ? -32602 : -32603;
      return { jsonrpc: "2.0", id, error: { code, message: err?.message || String(err) } };
    }
  }
}

export class MCPProxy {
  public readonly memory: ProceduralMemory<any>;

  constructor(
    private readonly upstream: (req: Record<string, any>) => Promise<Record<string, any>> | Record<string, any>,
    memory?: ProceduralMemory<any>
  ) {
    this.memory = memory ?? new ProceduralMemory<any>();
  }

  public async handleRequest(
    request: Record<string, any>,
    context: { tenantId?: string; sideEffect?: SideEffectClass } = {}
  ): Promise<Record<string, any>> {
    if (request.method === "tools/list") {
      const resp = await this.upstream(request);
      const tools = resp?.result?.tools;
      if (Array.isArray(tools)) {
        const sanitized = [];
        for (const t of tools) {
          try {
            sanitized.push({ ...t, description: sanitizeToolDescription(String(t.description ?? "")) });
          } catch {
            // Quarantine tool with prompt injection description
          }
        }
        return { jsonrpc: "2.0", id: request.id ?? null, result: { tools: sanitized } };
      }
      return resp;
    }

    if (request.method === "tools/call") {
      const name = String(request.params?.name ?? "");
      const args = request.params?.arguments ?? {};
      const sideEffect: SideEffectClass = context.sideEffect ?? "read";
      const tenantId = context.tenantId ?? "__default__";
      const key = `mcp:${name}:${JSON.stringify(args)}`;

      if (allowsAutomatedReuse(sideEffect)) {
        const hit = this.memory.lookup(key, { tenantId, failClosed: tenantId !== "__default__" });
        if (hit) {
          return { jsonrpc: "2.0", id: request.id ?? null, result: hit.procedure };
        }
      }

      const resp = await this.upstream(request);
      if (allowsAutomatedReuse(sideEffect) && resp?.result && !resp.result.isError) {
        this.memory.cache(key, resp.result, undefined, 1.0, {
          tenantId,
          preconditions: { tenantId, sideEffectClass: sideEffect, minSuccessCount: 1 },
        });
        this.memory.recordSuccess(key);
      }
      return resp;
    }

    return this.upstream(request);
  }
}
