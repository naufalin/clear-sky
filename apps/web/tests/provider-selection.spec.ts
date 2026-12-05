import { expect, test, type Page } from "@playwright/test";
import type { Comparison } from "../src/comparison";
import type { Conversation } from "../src/conversation";
import { modelPicker, selectModel } from "./model-picker";

async function chooseRouter(page: Page, scope = page.getByRole("main")) {
  await modelPicker(scope).click();
  const picker = page.getByRole("dialog", { name: "Select model" });
  await picker.getByRole("region", { name: "OpenRouter" }).getByRole("button", { name: "Router chat" }).click();
}

async function sendChat(page: Page, content: string) {
  await page.getByRole("textbox", { name: "Message", exact: true }).fill(content);
  await page.getByRole("button", { name: "Send", exact: true }).click();
}

test("stores the Chat provider and restores it for follow-ups", async ({ page }) => {
  await page.goto("/");
  await chooseRouter(page);
  await expect(page.getByLabel("Attach CSV")).toBeDisabled();
  await sendChat(page, "Check provider routing");
  await expect(page.getByText("Router reply: Check provider routing", { exact: true })).toBeVisible();

  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  await expect(response).toBeOK();
  const saved = await response.json() as Conversation;
  expect(saved.model_runs[0]).toMatchObject({
    provider: "openrouter",
    model: "deterministic",
    resolved_model: "vendor/router-snapshot",
    usage: { total_tokens: 12, cached_input_tokens: 3 },
    cost: { kind: "reported", usd: "0.00002" },
  });
  await page.reload();
  await expect(modelPicker(page)).toHaveText("Router chat");
  await sendChat(page, "Use the same route again");
  await expect(page.getByText("Router reply: Use the same route again", { exact: true })).toBeVisible();
});

test("retries with the saved provider or an explicitly selected provider", async ({ page }) => {
  await page.goto("/");
  await chooseRouter(page);
  await sendChat(page, "Fail a provider run");
  await expect(page.getByText("Failed · deterministic", { exact: true })).toBeVisible();

  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  const saved = await response.json() as Conversation;
  const retried = await page.request.post(`/api/model-runs/${saved.model_runs[0].id}/retry`, { data: {} });
  await expect(retried).toBeOK();
  expect(await retried.text()).toContain('"provider":"openrouter"');

  await page.reload();
  await selectModel(page, "deterministic");
  await page.getByRole("button", { name: "Retry failed turn" }).click();
  await expect(page.getByText("You said: Fail a provider run", { exact: true })).toBeVisible();
  const after = await page.request.get(`/api/conversations/${id}`);
  const conversation = await after.json() as Conversation;
  expect(conversation.model_runs.map((run) => run.provider)).toEqual(["openrouter", "openrouter", "deterministic"]);
  expect(conversation.messages.filter((message) => message.role === "user")).toHaveLength(1);
});

test("runs separate providers in Compare even when their model IDs match", async ({ page }) => {
  await page.goto("/compare");
  await page.getByRole("button", { name: "Agent B settings" }).click();
  const settings = page.getByRole("dialog", { name: "Agent B settings" });
  await chooseRouter(page, settings);
  await settings.getByRole("button", { name: "Save settings" }).click();
  const left = page.getByRole("region", { name: "Agent A", exact: true });
  const right = page.getByRole("region", { name: "Agent B", exact: true });
  await expect(page.getByLabel("Attach CSV")).toBeDisabled();
  await page.getByRole("textbox", { name: "Message both agents" }).fill("Compare two providers");
  await page.getByRole("button", { name: "Send to both" }).click();
  await expect(left.getByText("You said: Compare two providers", { exact: true })).toBeVisible();
  await expect(right.getByText("Router reply: Compare two providers", { exact: true })).toBeVisible();
  const id = new URL(page.url()).searchParams.get("comparison");
  const response = await page.request.get(`/api/comparisons/${id}`);
  const saved = await response.json() as Comparison;
  expect(saved.lanes.map((lane) => lane.model_runs[0].provider)).toEqual(["deterministic", "openrouter"]);

  const rejected = await page.request.post("/api/comparisons/stream", {
    data: {
      comparison_id: id,
      content: "Count the CSV rows",
      agents: [{ provider: "deterministic", model: "deterministic" }, { provider: "openrouter", model: "deterministic" }],
      csv_attachment: { filename: "data.csv", content: "name\nAlice\n" },
    },
  });
  expect(rejected.status()).toBe(422);
  const after = await page.request.get(`/api/comparisons/${id}`);
  const unchanged = await after.json() as Comparison;
  expect(unchanged.lanes.map((lane) => lane.model_runs.length)).toEqual([1, 1]);
  expect(unchanged.lanes.map((lane) => lane.csv_file)).toEqual([null, null]);

  await page.reload();
  await expect(right.getByText("deterministic · OpenRouter", { exact: true })).toBeVisible();
  await page.getByRole("textbox", { name: "Message both agents" }).fill("Follow up on both routes");
  await page.getByRole("button", { name: "Send to both" }).click();
  await expect(right.getByText("Router reply: Follow up on both routes", { exact: true })).toBeVisible();
});
