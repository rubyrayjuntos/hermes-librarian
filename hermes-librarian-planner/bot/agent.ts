import { defineAgent } from "@grok/agent-sdk";
import { fileURLToPath } from "node:url";

export default defineAgent({
  local: {
    cwd: fileURLToPath(new URL("../../", import.meta.url)),
  },
  model: {
    id: "grok-4.7",
    params: [
      { id: "reasoning_effort", value: "high" },
      { id: "fast", value: "true" },
    ],
  },
});
