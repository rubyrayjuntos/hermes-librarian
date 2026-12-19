import { defineEval } from "@grok/agent-sdk/evals";

export default defineEval({
  tags: ["smoke"],
  description: "The planner reads and searches the repository.",
  async test(t) {
    await t.send(
      'Read VISION.md and summarize the six values the repository is building. Do not query database memory.',
    );
    t.succeeded();
    t.calledTool("read_repo_file");
  },
});
