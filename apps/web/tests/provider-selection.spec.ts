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
  const retried = await page.request.post(`/api/model-runs/${saved.model_runs[0].id}/retry`, { headers: { Origin: new URL(page.url()).origin }, data: {} });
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
  await expect(left.getByText("Completed · deterministic", { exact: true })).toBeVisible();
  await expect(right.getByText("Completed · deterministic", { exact: true })).toBeVisible();
  await expect(page).toHaveURL(/\/compare\?comparison=[a-f0-9-]+$/);
  const id = new URL(page.url()).searchParams.get("comparison");
  const response = await page.request.get(`/api/comparisons/${id}`);
  await expect(response).toBeOK();
  const saved = await response.json() as Comparison;
  expect(saved.lanes.map((lane) => lane.model_runs[0].provider)).toEqual(["deterministic", "openrouter"]);

  const rejected = await page.request.post("/api/comparisons/stream", {
    headers: { Origin: new URL(page.url()).origin },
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

test("creates and revises an interactive artifact through OpenRouter", async ({ page }) => {
  await page.goto("/");
  await selectModel(page, "Router tools");
  await expect(page.getByLabel("Attach CSV")).toBeEnabled();
  await sendChat(page, "Create an interactive counter artifact");

  const workspace = page.getByRole("region", { name: "Artifact workspace" });
  const preview = workspace.frameLocator("iframe");
  await expect(preview.getByRole("heading", { name: "Router counter" })).toBeVisible();
  await preview.getByRole("button", { name: "Count" }).click();
  await expect(preview.getByText("1", { exact: true })).toBeVisible();

  await workspace.getByRole("button", { name: "Revise latest" }).click();
  await sendChat(page, "Rename the counter");
  await expect(preview.getByRole("heading", { name: "Renamed counter" })).toBeVisible();
  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  await expect(response).toBeOK();
  const saved = await response.json() as Conversation;
  const [original, revised] = saved.messages.flatMap((message) => message.artifacts);
  expect(revised.artifact_id).toBe(original.artifact_id);
  expect(revised.version).toBe(2);
  expect(saved.model_runs.map((run) => run.provider)).toEqual(["openrouter", "openrouter"]);
});

test("uses local CSV results for OpenRouter replies and retries only the failed HTML step", async ({ page }) => {
  test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires local Docker and the CSV sandbox image.");
  await page.goto("/");
  await selectModel(page, "Router tools");
  await page.getByLabel("Attach CSV").setInputFiles({
    name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from("region,amount\nEast,17\nWest,25\n"),
  });
  await sendChat(page, "Sum the amount column in the CSV");
  await expect(page.getByText("The amount column totals 42.", { exact: true })).toBeVisible();
  await sendChat(page, "Create an interactive HTML artifact from the CSV for the retry check");
  const retry = page.getByRole("button", { name: "Retry failed turn" });
  await expect(retry).toBeEnabled();
  await selectModel(page, "Router tools alternate");
  await retry.click();

  const preview = page.getByRole("region", { name: "Artifact workspace" }).frameLocator("iframe");
  await expect(preview.getByRole("heading", { name: "Router CSV total" })).toBeVisible();
  await expect(preview.getByText("42", { exact: true })).toBeVisible();
  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  await expect(response).toBeOK();
  const saved = await response.json() as Conversation;
  expect(saved.model_runs.map((run) => run.steps?.map((step) => step.kind))).toEqual([
    ["model_request", "python_execution", "summary_request"],
    ["model_request", "python_execution", "html_request"],
    ["html_request"],
  ]);
  expect(saved.model_runs[2].settings?.csv_result_run_id).toBe(saved.model_runs[1].id);
  expect(saved.model_runs[0].steps?.map((step) => step.reasoning_summary)).toEqual([
    "Plan the CSV calculation.", null, "Check the computed total.",
  ]);
  expect(Number(saved.model_runs[0].cost?.usd)).toBe(0.00004);
  expect(Number(saved.model_runs[1].cost?.usd)).toBe(0.00004);
  expect(Number(saved.model_runs[2].cost?.usd)).toBe(0.00002);
});

test("retries a failed CSV summary from the saved Python result", async ({ page }) => {
  test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires local Docker and the CSV sandbox image.");
  await page.goto("/");
  await selectModel(page, "Router tools");
  await page.getByLabel("Attach CSV").setInputFiles({
    name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from("region,amount\nEast,17\nWest,25\n"),
  });
  await sendChat(page, "Sum the amount in this CSV for the summary retry check");
  const failedActivity = page.getByRole("region", { name: "Run activity" })
    .filter({ has: page.getByRole("button", { name: /Activity Failed/ }) });
  const pythonStep = failedActivity.getByRole("listitem").filter({ hasText: "Run Python on CSV" });
  const summaryStep = failedActivity.getByRole("listitem").filter({ hasText: "Summarize CSV results" });
  const retry = summaryStep.getByRole("button", { name: "Retry failed turn" });
  await expect(retry).toBeEnabled();
  await expect(pythonStep).toContainText("Completed");
  await expect(summaryStep).toContainText("Failed");
  await expect(summaryStep.getByRole("alert")).toContainText("HTTP 502");
  await page.reload();
  await expect(pythonStep).toContainText("Completed");
  await expect(retry).toBeEnabled();
  await selectModel(page, "Router tools alternate");
  await retry.click();
  await expect(page.getByRole("log").getByText("The amount column totals 42.", { exact: true })).toBeVisible();
  const newActivity = page.getByRole("region", { name: "Run activity" })
    .filter({ has: page.getByRole("button", { name: /Activity Completed/ }) });
  const completed = newActivity.getByRole("button", { name: /Activity Completed/ });
  await expect(completed).toHaveAttribute("aria-expanded", "false");
  await completed.click();
  await expect(newActivity.getByRole("listitem")).toHaveCount(1);
  await expect(newActivity.getByRole("listitem")).toContainText("Summarize CSV results");
  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  await expect(response).toBeOK();
  const saved = await response.json() as Conversation;
  const [failed, finished] = saved.model_runs;
  expect(failed.steps?.at(-1)).toMatchObject({ kind: "summary_request", status: "failed" });
  expect(finished.steps).toMatchObject([{ kind: "summary_request", status: "completed" }]);
  expect(finished.settings?.csv_result_run_id).toBe(failed.id);
  expect(Number(finished.cost?.usd)).toBe(0.00002);
});

test("shares a CSV with a mixed-provider Compare when both models support tools", async ({ page }) => {
  test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires local Docker and the CSV sandbox image.");
  await page.goto("/compare");
  await page.getByRole("button", { name: "Agent B settings" }).click();
  const settings = page.getByRole("dialog", { name: "Agent B settings" });
  await selectModel(page, "Router tools", settings);
  await settings.getByRole("button", { name: "Save settings" }).click();
  await page.getByLabel("Attach CSV").setInputFiles({
    name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from("region,amount\nEast,17\nWest,25\n"),
  });
  await page.getByRole("textbox", { name: "Message both agents" }).fill("Analyze this CSV");
  await page.getByRole("button", { name: "Send to both" }).click();
  await expect(page.getByRole("region", { name: "Agent A", exact: true }).getByText("CSV data rows: 2.")).toBeVisible();
  await expect(page.getByRole("region", { name: "Agent B", exact: true }).getByText("The amount column totals 42.")).toBeVisible();
});
