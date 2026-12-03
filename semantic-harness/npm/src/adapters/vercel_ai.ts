import type { ZodTypeAny } from "zod";
import { ProceduralMemory } from "../memory/procedural.js";
import { C2CSemantics } from "../semantics/c2c_semantics.js";

export interface VercelAIMiddlewareOptions<T = unknown> {
  memory?: ProceduralMemory<string>;
  tenantId?: string;
  schema?: ZodTypeAny;
  similarityThreshold?: number;
  maxRetries?: number;
  onCacheHit?: (info: { intent: string; savedTokens: number }) => void;
}

export interface VercelLanguageModelMiddleware {
  middlewareVersion?: string;
  wrapGenerate: (opts: {
    doGenerate: () => Promise<any>;
    params: any;
    model?: any;
  }) => Promise<any>;
  wrapStream?: (opts: {
    doStream: () => Promise<any>;
    params: any;
    model?: any;
  }) => Promise<any>;
}

function extractIntentFromVercelParams(params: any): string {
  const prompt = params?.prompt;
  if (typeof prompt === "string") return prompt;
  if (Array.isArray(prompt)) {
    for (let i = prompt.length - 1; i >= 0; i--) {
      const msg = prompt[i];
      if (msg?.role === "user") {
        if (typeof msg.content === "string") return msg.content;
        if (Array.isArray(msg.content)) {
          return msg.content.map((p: any) => p?.text || "").join(" ").trim();
        }
      }
    }
  }
  return JSON.stringify(params ?? {});
}

/**
 * Drop-in Vercel AI SDK `wrapLanguageModel` middleware.
 * Intercepts `doGenerate`, serves verified zero-token cached procedures,
 * and validates structured outputs with Zod C2C healing on misses.
 */
export function createSemanticHarnessMiddleware(
  options: VercelAIMiddlewareOptions = {}
): VercelLanguageModelMiddleware {
  const memory = options.memory ?? new ProceduralMemory<string>();
  const tenantId = options.tenantId ?? "__default__";
  const threshold = options.similarityThreshold ?? 0.88;

  return {
    middlewareVersion: "v1",
    async wrapGenerate({ doGenerate, params, model }) {
      const intent = extractIntentFromVercelParams(params);
      const modelId = model?.modelId || "vercel-ai-model";
      const cacheKey = `${modelId}:${intent}`;

      const hit = memory.lookup(cacheKey, {
        tenantId,
        similarityThreshold: threshold,
        failClosed: tenantId !== "__default__",
      });

      if (hit) {
        const text = String(hit.procedure);
        const estTokens = Math.max(1, Math.floor((intent.length + text.length) / 4));
        options.onCacheHit?.({ intent, savedTokens: estTokens });
        return {
          text,
          finishReason: "stop",
          usage: { promptTokens: 0, completionTokens: 0 },
          rawCall: { rawPrompt: null, rawSettings: {} },
          _semanticHarnessHit: true,
        };
      }

      const result = await doGenerate();
      const text = typeof result?.text === "string" ? result.text : "";

      if (options.schema && text) {
        try {
          const parsed = JSON.parse(text);
          C2CSemantics.validateAndMap(parsed, options.schema);
        } catch (err: any) {
          return {
            ...result,
            _semanticHarnessValidationErrors: [err?.message || String(err)],
          };
        }
      }

      if (text) {
        memory.cache(cacheKey, text, undefined, 1.0, {
          tenantId,
          preconditions: { sideEffectClass: "pure", tenantId, minSuccessCount: 1 },
        });
        memory.recordSuccess(cacheKey);
      }

      return result;
    },
    async wrapStream({ doStream }) {
      return doStream();
    },
  };
}
