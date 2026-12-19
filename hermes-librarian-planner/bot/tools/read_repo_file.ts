import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { readFile } from "node:fs/promises";
import { isAbsolute, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot =
  process.env.HERMES_REPO_PATH ??
  fileURLToPath(new URL("../../../", import.meta.url));

export default defineTool({
  description:
    "Read a text file from the Hermes Librarian repository. The path must stay inside the checkout.",
  effect: "read",
  inputSchema: z.object({
    path: z.string().min(1),
    startLine: z.number().int().positive().optional(),
    endLine: z.number().int().positive().optional(),
  }),
  async execute({ path, startLine, endLine }) {
    const resolved = isAbsolute(path)
      ? resolve(path)
      : resolve(repoRoot, path);
    if (resolved !== resolve(repoRoot) && !resolved.startsWith(resolve(repoRoot) + sep)) {
      return { error: "Path is outside the Hermes Librarian checkout." };
    }

    const text = await readFile(resolved, "utf8");
    const lines = text.split("\n");
    const start = startLine ? startLine - 1 : 0;
    const end = endLine ? endLine : lines.length;
    if (start > lines.length) {
      return { error: "startLine is outside the file.", path };
    }
    return {
      path,
      lineCount: lines.length,
      text: lines.slice(start, end).join("\n"),
    };
  },
});
