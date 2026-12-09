import { defineConfig } from "@playwright/test";
import { browserSession } from "./tests/browser-auth";

const databaseUrl = process.env.TEST_DATABASE_URL;
if (!databaseUrl) {
  throw new Error("Set TEST_DATABASE_URL to a PostgreSQL database for browser tests.");
}

export default defineConfig({
  testDir: "tests",
  globalSetup: "./tests/browser-auth.ts",
  use: { baseURL: "http://127.0.0.1:5174", storageState: browserSession },
  webServer: [
    {
      command: "uv run --locked alembic upgrade head && uv run --locked python -m tests.browser_accounts && uv run --locked uvicorn tests.browser_app:app --host 127.0.0.1 --port 8011",
      cwd: "../api",
      env: {
        DATABASE_URL: databaseUrl,
        TEST_DATABASE_URL: databaseUrl,
        CLEAR_SKY_PROVIDER: "deterministic",
        CLEAR_SKY_DAILY_REQUEST_LIMIT: "100",
        OPENROUTER_API_KEY: "browser-test",
        SUBQ_API_KEY: "fixture-subq-key",
        CLEAR_SKY_OWNER_USERNAME: "playwright-owner",
        CLEAR_SKY_PROVIDER_HOSTS: "models.example.test",
        CLEAR_SKY_PROVIDER_ENCRYPTION_KEY: "cGxheXdyaWdodC1wcm92aWRlci10ZXN0LWtleSEhISE=",
        CLEAR_SKY_PREVIEW_EXTRA_LIBRARY_HOSTS: "library-assets.example.test",
      },
      port: 8011,
    },
    {
      command: "npm run dev -- --mode test --port 5174 --strictPort",
      env: { CLEAR_SKY_API_URL: "http://127.0.0.1:8011" },
      url: "http://127.0.0.1:5174",
    },
  ],
});
