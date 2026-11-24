import { spawn } from "node:child_process";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendDirectory = fileURLToPath(new URL(".", import.meta.url));
const baseURL = "http://127.0.0.1:5173";

async function isAvailable() {
  try {
    await fetch(baseURL, { signal: AbortSignal.timeout(1000) });
    return true;
  } catch {
    return false;
  }
}

async function stopProcessTree(child) {
  if (!child.pid || child.exitCode !== null || child.signalCode !== null) return;
  child.kill();
  await Promise.race([
    new Promise((resolveExit) => child.once("exit", resolveExit)),
    new Promise((resolveDelay) => setTimeout(resolveDelay, 5000)),
  ]);
  if (child.exitCode === null && child.signalCode === null) {
    throw new Error(`Vite process ${child.pid} did not stop during Playwright teardown.`);
  }
}

export default async function setup() {
  if (await isAvailable()) {
    if (process.env.CI) {
      throw new Error(`${baseURL} is already in use; CI requires an isolated frontend server.`);
    }
    return;
  }

  const child = spawn(
    process.execPath,
    [resolve(frontendDirectory, "node_modules/vite/bin/vite.js"), "--host", "127.0.0.1"],
    { cwd: frontendDirectory, stdio: "ignore", windowsHide: true },
  );
  let startupError;
  child.once("error", (error) => { startupError = error; });

  const deadline = Date.now() + 120_000;
  while (Date.now() < deadline) {
    if (startupError || child.exitCode !== null || child.signalCode !== null) {
      break;
    }
    if (await isAvailable()) {
      return async () => stopProcessTree(child);
    }
    await new Promise((resolveDelay) => setTimeout(resolveDelay, 250));
  }

  await stopProcessTree(child).catch(() => {});
  throw startupError || new Error(`Vite did not become available at ${baseURL}.`);
}
