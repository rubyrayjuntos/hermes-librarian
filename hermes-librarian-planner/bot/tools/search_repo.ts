import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { readdir, readFile } from "node:fs/promises";
import { join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot =
  process.env.HERMES_REPO_PATH ??
  fileURLToPath(new URL("../../../", import.meta.url));

const ignored = new Set([
  ".git",
  "node_modules",
  "__pycache__",
  ".pytest_cache",
  ".venv",
  "dist",
  "build",
]);

async function walk(directory: string, pattern: RegExp, limit: number, matches: string[]) {
  if (matches.length >= limit) return;
  const entries = await readdir(directory, { withFileTypes: true });
  for (const entry of entries) {
    if (matches.length >= limit) break;
    if (entry.name.startsWith(".agent-serve") || ignored.has(entry.name)) continue;
    const fullPath = join(directory, entry.name);
    if (entry.isDirectory()) {
      await walk(fullPath, pattern, limit, matches);
    } else if (entry.isFile()) {
      try {
        const text = await readFile(fullPath, "utf8");
        for (const [index, line] of text.split("\n").entries()) {
          if (pattern.test(line)) {
            matches.push(`${relative(repoRoot, fullPath)}:${index + 1}:${line.trim()}`);
            if (matches.length >= limit) break;
          }
        }
      } catch {
        // Binary and unreadable files are not repository text matches.
      }
    }
  }
}

export default defineTool({
  description:
    "Search repository text for a regular expression and return bounded file matches.",
  effect: "read",
  inputSchema: z.object({
    pattern: z.string().min(1),
    limit: z.number().int().min(1).max(200).default(50),
  }),
  async execute({ pattern, limit }) {
    const root = resolve(repoRoot);
    const regex = new RegExp(pattern, "i");
    const matches: string[] = [];
    await walk(root, regex, limit, matches);
    return { pattern, count: matches.length, matches };
  },
});
