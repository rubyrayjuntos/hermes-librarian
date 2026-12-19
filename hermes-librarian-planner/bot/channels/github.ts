import {
  defaultGitHubAuth,
  defaultOnComment,
  githubChannel,
} from "@grok/agent-sdk/channels/github";

export default githubChannel({
  botName: "hermes-librarian-planner",
  cursorAccount: {
    repos: ["rubyrayjuntos/hermes-librarian"],
    permissions: "read",
  },
  credentials: {
    webhookSecret: { secretName: "GITHUB_WEBHOOK_SECRET" },
  },
  onPullRequest: (ctx, pr) => {
    if (!["opened", "reopened", "synchronize", "ready_for_review"].includes(pr.action)) {
      return null;
    }
    return { auth: defaultGitHubAuth(ctx) };
  },
  onComment: (ctx, comment) =>
    defaultOnComment(ctx, comment, { botName: "hermes-librarian-planner" }),
});
