import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

const repoRoot = fileURLToPath(new URL("../../../", import.meta.url));
const runner = fileURLToPath(new URL("./hermes_memory.py", import.meta.url));
const maxOutputBytes = 1_000_000;

export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue };
export type JsonObject = { [key: string]: JsonValue };

export async function callHermesMemoryRunner(
  payload: Record<string, unknown>,
): Promise<JsonObject> {
  const python = process.env.HERMES_LIBRARIAN_PYTHON ?? "python3";
  const pythonPath = [
    `${repoRoot}/src`,
    `${repoRoot}`,
    process.env.PYTHONPATH,
  ]
    .filter(Boolean)
    .join(":");

  return new Promise((resolve, reject) => {
    const child = spawn(python, [runner], {
      cwd: repoRoot,
      env: { ...process.env, PYTHONPATH: pythonPath },
      stdio: ["pipe", "pipe", "pipe"],
    });
    let stdout = "";
    let stderr = "";
    let outputBytes = 0;
    let settled = false;
    const timer = setTimeout(() => {
      child.kill("SIGTERM");
      fail(new Error("Hermes memory operation timed out."));
    }, 300_000);

    const fail = (error: Error) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      reject(error);
    };

    child.stdout.setEncoding("utf8");
    child.stdout.on("data", (chunk: string) => {
      outputBytes += Buffer.byteLength(chunk);
      if (outputBytes > maxOutputBytes) {
        child.kill("SIGTERM");
        fail(new Error("Hermes memory operation exceeded the output limit."));
        return;
      }
      stdout += chunk;
    });
    child.stderr.setEncoding("utf8");
    child.stderr.on("data", (chunk: string) => {
      if (stderr.length < 4000) stderr += chunk.slice(0, 4000 - stderr.length);
    });
    child.on("error", () => fail(new Error("Could not start the Python memory runner.")));
    child.on("close", (code) => {
      if (settled) return;
      clearTimeout(timer);
      let parsed: {
        ok?: boolean;
        result?: JsonObject;
        error?: string;
      };
      try {
        parsed = JSON.parse(stdout) as typeof parsed;
      } catch {
        const detail = stderr.trim() ? " Check that the repository Python dependencies are available." : "";
        fail(new Error(`Python memory runner returned no valid result.${detail}`));
        return;
      }
      if (code !== 0 || !parsed.ok || !parsed.result) {
        fail(new Error(parsed.error ?? "Python memory operation failed."));
        return;
      }
      settled = true;
      resolve(parsed.result);
    });
    child.stdin.end(JSON.stringify(payload));
  });
}
