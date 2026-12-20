import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { callHermesMemoryRunner } from "../lib/python_bridge.js";

export default defineTool({
  description:
    "Run an exploratory LongMemEval-S benchmark from an explicit, reproducible execution manifest. Retrieval uses a preloaded disposable database; rapid/full profiles provision and clean up an isolated database and require approval, a pinned dataset, Docker, and model credentials.",
  effect: ({ profile }) => (profile === "retrieval" ? "read" : "write"),
  needsApproval: ({ profile }) => profile !== "retrieval",
  inputSchema: z.object({
    profile: z.enum(["retrieval", "rapid", "full"]),
    baseline_revision: z.string().min(1),
    candidate_revision: z.string().min(1),
    question_ids: z.array(z.string().min(1)).min(1).max(500),
    retrieval_arms: z.array(z.string().regex(/^[a-z][a-z0-9_-]{0,63}$/)).min(1),
    checkpoint_policy: z.enum(["fresh", "compatible_reuse", "auto"]),
    answer_model: z.string().min(1),
    judge_model: z.string().min(1),
    max_spend_usd: z.number().min(0),
    timeout_seconds: z.number().int().min(30).max(86400),
    release_gate_authorized: z.boolean().optional(),
  }),
  async execute(manifest, ctx) {
    const report = await callHermesMemoryRunner(
      { mode: "benchmark", execution_manifest: manifest },
      { timeoutMs: manifest.timeout_seconds * 1000 },
    );
    const runId = String(report.run_id);
    const artifact = await ctx.artifacts.tag({
      kind: "memory-benchmark",
      key: runId,
      title: `LongMemEval-S retrieval ${runId}`,
      data: {
        runId,
        suite: "LongMemEval-S retrieval",
        repositoryRevision: String(
          report.repository_revision ??
            (report.revisions as Record<string, unknown> | undefined)?.candidate ??
            manifest.candidate_revision,
        ),
        result: report,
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
