import { expect, test } from "@playwright/test";
import { browserPassword } from "./browser-auth";
import { selectModel } from "./model-picker";
import type { Conversation } from "../src/conversation";

test("owner saves an API connection and uses its model in Chat and Compare", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Model providers" }).click();
  await page.getByRole("button", { name: "Add provider" }).click();
  await page.getByLabel("Provider name").fill("Fixture provider");
  await page.getByLabel("Base URL").fill("https://models.example.test/v1");
  await page.getByLabel("API key").fill("fixture-custom-key");
  await page.getByRole("button", { name: "Test connection" }).click();
  await page.getByRole("checkbox", { name: /Fixture model/ }).check();
  await page.getByRole("button", { name: "Save provider" }).click();
  await expect(page.getByRole("heading", { name: "Fixture provider" })).toBeVisible();
  const saved = await page.request.get("/api/provider-settings");
  await expect(saved).toBeOK();
  expect(await saved.text()).not.toContain("fixture-custom-key");

  await page.goto("/");
  await selectModel(page, "fixture-chat");
  await expect(page.getByLabel("Attach CSV")).toBeDisabled();
  await page.getByRole("textbox", { name: "Message", exact: true }).fill("Check custom chat");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText("Custom reply: Check custom chat", { exact: true })).toBeVisible();
  await expect(page.getByText("Completed · fixture-chat", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "Model providers" }).click();
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await page.getByRole("checkbox", { name: "Tools for fixture-chat" }).check();
  await page.getByRole("button", { name: "Save provider" }).click();
  await expect(page.getByText("Tools enabled for 1 model")).toBeVisible();

  await page.goto("/compare");
  await page.getByRole("button", { name: "Agent B settings" }).click();
  await selectModel(page, "fixture-chat");
  await page.getByRole("button", { name: "Save settings" }).click();
  await page.getByRole("textbox", { name: "Message both agents" }).fill("Check custom compare");
  await page.getByRole("button", { name: "Send to both" }).click();
  await expect(page.getByRole("region", { name: "Agent B", exact: true })
    .getByText("Custom reply: Check custom compare", { exact: true })).toBeVisible();
  await expect(page.getByText("Completed · fixture-chat", { exact: true })).toBeVisible();
  await page.getByRole("textbox", { name: "Message both agents" }).fill("Create an interactive HTML page with a counter");
  await page.getByRole("button", { name: "Send to both" }).click();
  const lane = page.getByRole("region", { name: "Agent B", exact: true });
  await expect(lane.getByRole("button", { name: "Open Fixture counter preview" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Stop both" })).toHaveCount(0);

  await page.getByRole("link", { name: "Model providers" }).click();
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await expect(page.getByLabel("API key")).toHaveValue("");
  await page.getByRole("button", { name: "Test connection" }).click();
  await expect(page.getByText("Found 1 models", { exact: false })).toBeVisible();
  await page.getByLabel("Enable for Chat and Compare").uncheck();
  await page.getByRole("button", { name: "Save provider" }).click();
  await expect(page.getByText("Disabled", { exact: true })).toBeVisible();
  const catalog = await page.request.get("/api/models");
  expect(await catalog.text()).not.toContain("fixture-chat");
});

test("an invited account can select SubQ and cannot manage providers", async ({ page }) => {
  await page.context().clearCookies();
  await page.goto("/");
  const signIn = await page.request.post("/api/session", {
    headers: { Origin: new URL(page.url()).origin },
    data: { username: "playwright-guest", password: browserPassword },
  });
  await expect(signIn).toBeOK();
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Model providers" })).toHaveCount(0);
  await selectModel(page, "subq-savant-latest");
  await expect(page.getByLabel("Attach CSV")).toBeEnabled();
  await page.getByRole("textbox", { name: "Message", exact: true }).fill("Check SubQ chat");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText("Custom reply: Check SubQ chat", { exact: true })).toBeVisible();
  const settings = await page.request.get("/api/provider-settings");
  expect(settings.status()).toBe(403);
  const testConnection = await page.request.post("/api/provider-settings/test", {
    headers: { Origin: new URL(page.url()).origin },
    data: { base_url: "https://api.subq.ai/v1", api_key: "test-key" },
  });
  expect(testConnection.status()).toBe(403);
});

test("SubQ saves a dashboard built from a local CSV result", async ({ page }) => {
  test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires the local CSV sandbox.");
  await page.goto("/");
  await selectModel(page, "subq-savant-latest");
  await page.getByLabel("Attach CSV").setInputFiles({
    name: "amounts.csv", mimeType: "text/csv", buffer: Buffer.from("amount\n17\n25\n"),
  });
  await page.getByRole("textbox", { name: "Message", exact: true }).fill(
    "Create an interactive HTML dashboard for the total amount in this CSV",
  );
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const workspace = page.getByRole("region", { name: "Artifact workspace" });
  await expect(workspace.frameLocator("iframe").getByText("42", { exact: true })).toBeVisible();
  const savedId = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${savedId}`);
  await expect(response).toBeOK();
  const saved = await response.json() as Conversation;
  expect(saved.model_runs[0].provider).toBe("subq");
  expect(saved.model_runs[0].steps?.map(({ kind, status }) => [kind, status])).toEqual([
    ["model_request", "completed"], ["python_execution", "completed"], ["html_request", "completed"],
  ]);
  await page.reload();
  await page.getByRole("button", { name: "Open Router CSV total preview" }).click();
  await expect(workspace.frameLocator("iframe").getByText("42", { exact: true })).toBeVisible();
});

test("rejects unlisted endpoints and omits credentials from validation errors", async ({ page }) => {
  await page.goto("/settings/providers");
  const headers = { Origin: new URL(page.url()).origin };
  const blocked = await page.request.post("/api/provider-settings/test", {
    headers,
    data: { base_url: "https://unlisted.example.test/v1", api_key: "test-secret" },
  });
  expect(blocked.status()).toBe(422);
  expect(await blocked.text()).not.toContain("test-secret");

  const invalid = await page.request.post("/api/provider-settings", {
    headers,
    data: { base_url: "https://models.example.test/v1", api_key: "test-secret", models: [] },
  });
  expect(invalid.status()).toBe(422);
  expect(await invalid.text()).not.toContain("test-secret");
});
