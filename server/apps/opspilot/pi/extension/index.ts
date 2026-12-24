import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { connect } from "./bridge.ts";
import { registerProvider } from "./provider.ts";
import { registerTools } from "./tools.ts";

export default async function (pi: ExtensionAPI) {
  const host = connect();
  const config = await host.call("init", { key: process.env.OPSPILOT_PIPE_KEY });
  registerProvider(pi, host, config);
  registerTools(pi, host, config.tools);
  pi.on("before_agent_start", () => ({ systemPrompt: config.prompt }));
  pi.on("session_shutdown", () => { host.close(); });
}
