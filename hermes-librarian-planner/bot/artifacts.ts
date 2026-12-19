import { defineArtifacts } from "@grok/agent-sdk/artifacts";
import * as z from "zod/v4";

export default defineArtifacts({
  kinds: {
    "memory-benchmark": {
      description:
        "A reproducible Hermes Librarian benchmark report with fixture and source revision hashes.",
      schema: z.object({
        runId: z.string(),
        suite: z.string(),
        repositoryRevision: z.string(),
      }),
    },
  },
});
