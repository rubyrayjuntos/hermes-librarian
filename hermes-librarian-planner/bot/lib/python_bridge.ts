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

export class PythonBridgeError extends Error {
  constructor(
    message: string,
    readonly code: "spawn_failed" | "timeout" | "output_limit" | "invalid_response" | "runner_failed",
  ) {
    super(message);
    this.name = "PythonBridgeError";
  }
}

export async function callHermesMemoryRunner(
  payload: Record<string, unknown>,
  options: { timeoutMs?: number; signal?: AbortSignal } = {},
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
    const terminateChild = () => {
      child.kill("SIGTERM");
      const killTimer = setTimeout(() => {
        if (child.exitCode === null) child.kill("SIGKILL");
      }, 5_000);
      killTimer.unref();
    };
    const timeoutMs = options.timeoutMs ?? 300_000;
    const timer = setTimeout(() => {
      terminateChild();
      fail(new PythonBridgeError("Hermes memory operation timed out.", "timeout"));
    }, timeoutMs);

    const fail = (error: Error) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      options.signal?.removeEventListener("abort", onAbort);
      reject(error);
    };
    const onAbort = () => {
      terminateChild();
      fail(new PythonBridgeError("Hermes memory operation was cancelled.", "runner_failed"));
    };
    options.signal?.addEventListener("abort", onAbort, { once: true });

    child.stdout.setEncoding("utf8");
    child.stdout.on("data", (chunk: string) => {
      outputBytes += Buffer.byteLength(chunk);
      if (outputBytes > maxOutputBytes) {
        terminateChild();
        fail(new PythonBridgeError("Hermes memory operation exceeded the output limit.", "output_limit"));
        return;
      }
      stdout += chunk;
    });
    child.stderr.setEncoding("utf8");
    child.stderr.on("data", (chunk: string) => {
      if (stderr.length < 4000) stderr += chunk.slice(0, 4000 - stderr.length);
    });
    child.on("error", () => fail(new PythonBridgeError("Could not start the Python memory runner.", "spawn_failed")));
    child.on("close", (code) => {
      if (settled) return;
      clearTimeout(timer);
      options.signal?.removeEventListener("abort", onAbort);
      let parsed: {
        ok?: boolean;
        result?: JsonObject;
        error?: string;
      };
      try {
        parsed = JSON.parse(stdout) as typeof parsed;
      } catch {
        const detail = stderr.trim() ? " Check that the repository Python dependencies are available." : "";
        fail(new PythonBridgeError(`Python memory runner returned no valid result.${detail}`, "invalid_response"));
        return;
      }
      if (code !== 0 || !parsed.ok || !parsed.result) {
        fail(new PythonBridgeError(parsed.error ?? "Python memory operation failed.", "runner_failed"));
        return;
      }
      settled = true;
      resolve(parsed.result);
    });
    child.stdin.end(JSON.stringify(payload));
  });
}
