import { defineArtifacts } from "@grok/agent-sdk/artifacts";
import * as z from "zod/v4";

const section = z.record(z.string(), z.unknown());
const benchmarkResult = z.object({
  schema_version: z.literal("1.0"),
  run_id: z.string(),
  status: z.string(),
  evidence_class: z.literal("exploratory"),
  execution_manifest: section,
  revisions: section,
  environment: section,
  dataset: section,
  checkpoint: section,
  models: section,
  property_test_gate: section,
  ingestion: section,
  inference: section,
  pgvector: section,
  graph: section,
  retrieval: section,
  answer_evaluation: section,
  comparison: section,
  resources: section,
  cost: section,
  limitations: z.array(z.string()),
  artifacts: z.array(z.unknown()),
  cleanup: section,
});

export default defineArtifacts({
  kinds: {
    "memory-benchmark": {
      description:
        "A reproducible Hermes Librarian benchmark report with fixture and source revision hashes.",
      schema: z.object({
        runId: z.string(),
        suite: z.string(),
        repositoryRevision: z.string(),
        result: benchmarkResult,
      }),
    },
  },
});
