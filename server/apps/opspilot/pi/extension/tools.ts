import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import type { TSchema } from "typebox";
import type { Bridge } from "./bridge.ts";

export interface ToolSpec {
  name: string;
  description: string;
  parameters: TSchema;
  active: boolean;
}

export function registerTools(pi: ExtensionAPI, host: Bridge, tools: ToolSpec[]) {
  let stopped = false;
  for (const tool of tools) {
    pi.registerTool({
      name: tool.name, label: tool.name, description: tool.description,
      parameters: tool.parameters, defaultActive: tool.active, executionMode: "sequential",
      async execute(id, args) {
        if (stopped) throw new Error("Run stopped");
        const result = await host.call("tool", { id, name: tool.name, args });
        if (result.active) pi.setActiveTools(result.active);
        stopped = !!result.stop;
        if (result.error) throw new Error(result.content);
        return { content: [{ type: "text", text: result.content }], details: {}, terminate: stopped };
      },
    });
  }
}
