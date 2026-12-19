import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { callHermesMemoryRunner } from "../lib/python_bridge.js";

export default defineTool({
  description:
    "Search the current Hermes Librarian memory using the configured owner/profile scope. Returns source-qualified references and matching memory text. Read-only.",
  effect: "read",
  inputSchema: z.object({
    query: z.string().trim().min(1).max(2000),
    limit: z.number().int().min(1).max(10).default(5),
  }),
  async execute({ query, limit }) {
    const result = await callHermesMemoryRunner({ mode: "search", query, limit });
    return { ...result };
  },
});
