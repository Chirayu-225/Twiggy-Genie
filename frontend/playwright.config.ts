import { defineConfig } from "@playwright/test";

// The smoke test runs against the real backend serving the built UI with a scripted fake LLM
// (backend/tests/e2e_server.py). Start it first, or let `webServer` start it.
const port = Number(process.env.E2E_PORT ?? 8765);
const python = process.env.E2E_PYTHON ?? "python";

export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    // CHROME_PATH lets the test use an installed Chrome when Playwright's own browser is not installed.
    launchOptions: process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {},
  },
  webServer: {
    command: `${python} ../backend/tests/e2e_server.py --port ${port} --dist out`,
    url: `http://127.0.0.1:${port}/health`,
    reuseExistingServer: true,
    timeout: 60_000,
  },
});
