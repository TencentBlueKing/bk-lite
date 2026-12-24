import { streamSimple as openai } from "@earendil-works/pi-ai/api/openai-completions";
import { streamSimple as anthropic } from "@earendil-works/pi-ai/api/anthropic-messages";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import type { Bridge } from "./bridge.ts";

export function registerProvider(pi: ExtensionAPI, host: Bridge, config: {
  protocol: string, contextWindow: number, maxTokens: number
}) {
  const useAnthropic = config.protocol === "anthropic";
  pi.registerProvider("opspilot", {
    api: "opspilot-host",
    baseUrl: "https://opspilot.invalid",
    apiKey: "host-managed",
    models: [{
      id: "bound", name: "OpsPilot", reasoning: false, input: ["text", "image"],
      contextWindow: config.contextWindow, maxTokens: config.maxTokens,
      cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
    }],
    streamSimple(model, context, options) {
      const fetch: typeof globalThis.fetch = async (url, init) => {
        const payload = await new Request(url, init).json();
        const chunks = host.request("model", payload);
        const body = new ReadableStream({
          async pull(controller) {
            const next = await chunks.next();
            if (next.done) controller.close();
            else controller.enqueue(Buffer.from(next.value, "base64"));
          },
        });
        return new Response(body, { headers: { "content-type": "text/event-stream" } });
      };
      const opts = { ...options, maxRetries: 0, fetch, cacheRetention: "none" as const };
      return useAnthropic
        ? anthropic({ ...model, api: "anthropic-messages", compat: undefined }, context, opts)
        : openai({ ...model, api: "openai-completions", compat: { supportsStore: false, maxTokensField: "max_tokens" } }, context, opts);
    },
  });
}
