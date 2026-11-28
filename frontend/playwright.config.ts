import { defineConfig } from "@playwright/test";

// Smoke test of the shell (Abschnitt 21, B5). Against the real API: start backend + `npm run dev`;
// against fixtures: `npm run dev:mock`. BASE_URL overrides the target.
export default defineConfig({
  testDir: "e2e",
  use: { baseURL: process.env.BASE_URL ?? "http://localhost:5173" },
  webServer: process.env.BASE_URL
    ? undefined
    : { command: "npm run dev:mock", url: "http://localhost:5173", reuseExistingServer: true, timeout: 120_000 },
});
