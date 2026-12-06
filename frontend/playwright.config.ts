import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "@playwright/test";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const pwRoot = path.join(os.tmpdir(), "mi9-playwright-e2e");
const pwDataDir = path.join(pwRoot, "data");
const pwProjDir = path.join(pwRoot, "projects");

fs.mkdirSync(pwDataDir, { recursive: true });
fs.mkdirSync(pwProjDir, { recursive: true });

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: {
    timeout: 12_000,
  },
  retries: 0,
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:18088",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: "..\\backend\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18088",
    cwd: path.resolve(__dirname, "../backend"),
    url: "http://127.0.0.1:18088/api/health",
    reuseExistingServer: false,
    timeout: 60_000,
    env: {
      ...process.env,
      DEMO_MODE: "true",
      DATA_DIR: pwDataDir,
      PROJECTS_DIR: pwProjDir,
      ALLOWED_FILE_ROOTS: pwProjDir,
      SECRET_KEY: "playwright-e2e-secret-key-at-least-32-chars",
      ADMIN_PASSWORD: "changeme-mi9",
      MI9_HOST: "127.0.0.1",
      MI9_PORT: "18088",
    },
  },
});
