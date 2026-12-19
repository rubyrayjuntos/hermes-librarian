import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { callHermesMemoryRunner } from "../lib/python_bridge.js";

export default defineTool({
  description:
    "Run a citable, retrieval-only LongMemEval-S benchmark against the current provider. Compares pgvector-only retrieval with the opt-in claim-graph plus pgvector path. Requires a disposable *_eval database, the pinned dataset, and its completed ingest checkpoint. No answer or judge model calls are made.",
  effect: "read",
  inputSchema: z.object({
    limit: z.number().int().min(1).max(500).default(500),
  }),
  async execute({ limit }, ctx) {
    const report = await callHermesMemoryRunner({ mode: "benchmark", limit });
    const runId = String(report.run_id);
    const artifact = await ctx.artifacts.tag({
      kind: "memory-benchmark",
      key: runId,
      title: `LongMemEval-S retrieval ${runId}`,
      data: {
        runId,
        benchmark: "LongMemEval-S retrieval",
        repositoryRevision: String(report.repository_revision),
      },
      contents: JSON.stringify(report, null, 2),
      contentType: "application/json",
    });
    return {
      ...report,
      artifact: { id: artifact.id, title: artifact.title },
    };
  },
});
