import { expect, test, type Page } from "@playwright/test";
import { selectModel } from "./model-picker";
import type { Comparison } from "../src/comparison";

async function setAgent(page: Page, name: string, model: string, prompt = "") {
  await page.getByRole("button", { name: `${name} settings`, exact: true }).click();
  const settings = page.getByRole("dialog", { name: `${name} settings` });
  await selectModel(page, model, settings);
  await settings.getByRole("textbox", { name: "System prompt" }).fill(prompt);
  await settings.getByRole("button", { name: "Save settings" }).click();
}

async function sendToBoth(page: Page, text: string) {
  await page.getByRole("textbox", { name: "Message both agents" }).fill(text);
  await page.getByRole("button", { name: "Send to both" }).click();
}

async function savedComparison(page: Page): Promise<Comparison> {
  const id = new URL(page.url()).searchParams.get("comparison");
  const response = await page.request.get(`/api/comparisons/${id}`);
  await expect(response).toBeOK();
  return response.json() as Promise<Comparison>;
}

test("exports the attached CSV in both lanes and repairs one invalid generated file", async ({ page }) => {
  test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires local Docker and the CSV sandbox image.");
  await page.goto("/compare");
  const left = page.getByRole("region", { name: "Agent A", exact: true });
  const right = page.getByRole("region", { name: "Agent B", exact: true });
  await setAgent(page, "Agent B", "Router tools");
  const data = "region,amount\r\nEast,11\r\nWest,23\r\nEast,8\r\n";
  await page.getByLabel("Attach CSV").setInputFiles({ name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from(data) });
  await sendToBoth(page, "Export the regional totals as CSV");
  const sample = left.getByRole("link", { name: "Download sample.csv", exact: true });
  const totals = right.getByRole("link", { name: "Download regional-totals.csv", exact: true });
  await expect(sample).toBeVisible();
  await expect(totals).toBeVisible();
  await page.reload();
  const read = async (path: string | null) => (await page.request.get(path!)).text();
  expect(await read(await sample.getAttribute("href"))).toBe(data);
  expect(await read(await totals.getAttribute("href"))).toBe("region,total\r\nEast,19\r\nWest,23\r\n");

  let saved = await savedComparison(page);
  expect(saved.lanes[1].model_runs[0].steps?.map(({ kind, status }) => [kind, status])).toEqual([
    ["model_request", "completed"], ["csv_generation", "failed"],
    ["model_request", "completed"], ["csv_generation", "completed"],
  ]);

  await sendToBoth(page, "Export the totals as CSV and fail both attempts");
  await expect(right.getByText("Every CSV row must have the same number of columns.", { exact: true })).toBeVisible();
  await expect(sample).toHaveCount(2);
  await expect(totals).toHaveCount(1);
  saved = await savedComparison(page);
  expect(saved.lanes[1].model_runs[1].steps?.filter((step) => step.kind === "csv_generation")
    .map((step) => step.status)).toEqual(["failed", "failed"]);
});

test.describe("message actions on a touch screen", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });

  test("copies the visible agent reply and reuses a prompt in the shared composer", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.goto("/compare");
    await setAgent(page, "Agent A", "test-priced");
    await page.getByRole("button", { name: "Agent B", exact: true }).tap();
    await setAgent(page, "Agent B", "deterministic");
    await page.getByRole("button", { name: "Agent A", exact: true }).tap();
    const prompt = "Compare these two replies";
    await sendToBoth(page, prompt);
    const left = page.getByRole("region", { name: "Agent A", exact: true });
    const right = page.getByRole("region", { name: "Agent B", exact: true });
    await expect(left.getByText("Usage is available.", { exact: true })).toBeVisible();
    const copyLeftReply = left.getByRole("button", { name: "Copy reply" });
    await copyLeftReply.tap();
    await expect(copyLeftReply).toHaveAttribute("title", "Copied");
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("Usage is available.");

    await page.getByRole("button", { name: "Agent B", exact: true }).tap();
    const copyReply = right.getByRole("button", { name: "Copy reply" });
    await copyReply.tap();
    await expect(copyReply).toHaveAttribute("title", "Copied");
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(`You said: ${prompt}`);

    await right.getByRole("button", { name: "Reuse prompt" }).tap();
    const composer = page.getByRole("textbox", { name: "Message both agents" });
    await expect(composer).toHaveValue(prompt);
    await expect(composer).toBeFocused();
    await expect(right.getByRole("article")).toHaveCount(2);
  });
});

test("reopens a comparison and sends the same follow-up with separate histories", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Compare agents" }).click();
  const left = page.getByRole("region", { name: "Agent A", exact: true });
  const right = page.getByRole("region", { name: "Agent B", exact: true });
  await setAgent(page, "Agent A", "deterministic", "Keep it brief.");
  await setAgent(page, "Agent B", "test-priced", "Include details.");
  await sendToBoth(page, "Compare two agent settings");
  await expect(left.getByText("You said: Compare two agent settings", { exact: true })).toBeVisible();
  await expect(right.getByText("Usage is available.", { exact: true })).toBeVisible();
  await expect(right.getByText("$0.000015825 (estimated)", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Stop both" })).toHaveCount(0);
  const url = page.url();
  const saved = await savedComparison(page);
  expect(saved.lanes[0].id).not.toBe(saved.lanes[1].id);
  expect(saved.lanes[0].model_runs[0].comparison_turn_id).toBeTruthy();
  expect(saved.lanes[0].model_runs[0].comparison_turn_id).toBe(saved.lanes[1].model_runs[0].comparison_turn_id);

  await page.getByRole("link", { name: "New comparison" }).click();
  await page.getByRole("combobox", { name: "Saved comparisons" }).selectOption(saved.id);
  await expect(page).toHaveURL(url);
  await expect(left.getByText("Completed · deterministic", { exact: true })).toBeVisible();
  await expect(right.getByText("Completed · test-priced", { exact: true })).toBeVisible();
  await sendToBoth(page, "What did I ask?");
  await expect(left.getByText("Earlier messages: 2. Earlier you said: Compare two agent settings You said: What did I ask?", { exact: true })).toBeVisible();
  await expect(right.getByText("Completed · test-priced", { exact: true })).toHaveCount(2);
  const followed = await savedComparison(page);
  for (const [side, lane] of followed.lanes.entries()) {
    const response = await page.request.get(`/api/model-runs/${lane.model_runs[1].id}`);
    await expect(response).toBeOK();
    expect(await response.json()).toMatchObject({
      system_prompt: side === 0 ? "Keep it brief." : "Include details.",
      input_messages: [
        { role: "user", content: "Compare two agent settings" },
        { role: "assistant", content: side === 0 ? "You said: Compare two agent settings" : "Usage is available." },
        { role: "user", content: "What did I ask?" },
      ],
    });
  }
});

test("shows saved provider errors and retries only the failed lane with its saved settings", async ({ page }) => {
  await page.goto("/compare");
  const left = page.getByRole("region", { name: "Agent A", exact: true });
  const right = page.getByRole("region", { name: "Agent B", exact: true });
  await setAgent(page, "Agent B", "Router chat", "Use the original settings.");
  const prompt = `Check single-lane retry ${Date.now()}`;
  await sendToBoth(page, prompt);
  await expect(left.getByText(`You said: ${prompt}`, { exact: true })).toBeVisible();
  await expect(right.getByText("The provider rate-limited this request (HTTP 429). Wait before retrying.")).toBeVisible();
  const saved = await savedComparison(page);
  const originalRun = saved.lanes[1].model_runs[0];

  await page.reload();
  await expect(right.getByText(/HTTP 429/)).toBeVisible();
  await setAgent(page, "Agent B", "deterministic-alt", "Use these settings for future turns.");
  const override = await page.request.post(`/api/model-runs/${originalRun.id}/retry`, {
    headers: { Origin: new URL(page.url()).origin },
    data: { provider: "deterministic", model: "deterministic-alt" },
  });
  expect(override.status()).toBe(422);
  const retry = right.getByRole("button", { name: "Retry Agent B" });
  await retry.click();
  await expect(right.getByText("The provider could not find this model or route (HTTP 404).")).toBeVisible();
  await expect(right.getByText("Raw OpenRouter response fixture.")).toHaveCount(0);
  await retry.click();
  await expect(right.getByText(`Router reply: ${prompt}`, { exact: true })).toBeVisible();
  await expect(retry).toHaveCount(0);

  const after = await savedComparison(page);
  expect(after.lanes[0]).toEqual(saved.lanes[0]);
  expect(after.lanes[1].messages.filter((message) => message.role === "user")).toHaveLength(1);
  const attempts = after.lanes[1].model_runs;
  expect(attempts.map((run) => run.status)).toEqual(["failed", "failed", "completed"]);
  for (const attempt of attempts) {
    expect(attempt).toMatchObject({
      provider: originalRun.provider,
      model: originalRun.model,
      system_prompt: originalRun.system_prompt,
      settings: originalRun.settings,
      comparison_turn_id: originalRun.comparison_turn_id,
      user_message_id: originalRun.user_message_id,
    });
  }

  const stale = await page.request.post(`/api/model-runs/${originalRun.id}/retry`, { headers: { Origin: new URL(page.url()).origin }, data: {} });
  expect(stale.status()).toBe(409);
});

test("keeps the other lane running and rejects a second send while the pair is busy", async ({ page }) => {
  await page.goto("/compare");
  const left = page.getByRole("region", { name: "Agent A", exact: true });
  const right = page.getByRole("region", { name: "Agent B", exact: true });
  await setAgent(page, "Agent A", "deterministic");
  await setAgent(page, "Agent B", "test-stall");
  await sendToBoth(page, "Check parallel replies");
  await expect(right.getByText("Waiting for Stop", { exact: true })).toBeVisible();
  await expect(left.getByText("Completed · deterministic", { exact: true })).toBeVisible();
  const activityA = left.getByRole("region", { name: "Run activity" });
  const activityB = right.getByRole("region", { name: "Run activity" });
  await expect(activityA.getByRole("button", { name: /Activity Completed/ })).toHaveAttribute("aria-expanded", "false");
  await expect(activityB.getByRole("button", { name: /Activity Running/ })).toHaveAttribute("aria-expanded", "true");
  await expect(activityB.getByRole("listitem")).toContainText("Writing reply…");
  const id = new URL(page.url()).searchParams.get("comparison");
  const duplicate = await page.request.post("/api/comparisons/stream", {
    headers: { Origin: new URL(page.url()).origin },
    data: { comparison_id: id, content: "Concurrent send", agents: [{ model: "deterministic" }, { model: "deterministic" }] },
  });
  expect(duplicate.status()).toBe(409);
  await right.getByRole("button", { name: "Stop Agent B" }).click();
  await expect(right.getByText("Cancelled · test-stall", { exact: true })).toBeVisible();
  await expect(activityB.getByRole("button", { name: /Activity Cancelled/ })).toBeVisible();
  await expect(activityA.getByRole("button", { name: /Activity Completed/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Stop both" })).toHaveCount(0);
  const saved = await savedComparison(page);
  expect(saved.lanes.map((lane) => lane.model_runs.map((run) => run.status))).toEqual([["completed"], ["cancelled"]]);

  const invalid = await page.request.post("/api/comparisons/stream", {
    headers: { Origin: new URL(page.url()).origin },
    data: { comparison_id: id, content: "Invalid settings", agents: [{ model: "deterministic" }, { model: "missing-model" }] },
  });
  expect(invalid.status()).toBe(422);
  const afterInvalid = await savedComparison(page);
  expect(afterInvalid.lanes.map((lane) => lane.model_runs.map((run) => run.id)))
    .toEqual(saved.lanes.map((lane) => lane.model_runs.map((run) => run.id)));

  await setAgent(page, "Agent A", "test-failure");
  await setAgent(page, "Agent B", "deterministic");
  await sendToBoth(page, "Check failed lane");
  await expect(left.getByText("Failed · test-failure", { exact: true })).toBeVisible();
  await expect(right.getByText("Completed · deterministic", { exact: true })).toBeVisible();
});

test("restores an OpenRouter summary only in the lane that produced it", async ({ page }) => {
  await page.goto("/compare");
  await setAgent(page, "Agent A", "Router reasoning");
  await setAgent(page, "Agent B", "Router chat");
  const response = page.waitForResponse((reply) => reply.url().endsWith("/api/comparisons/stream"));
  await sendToBoth(page, "Compare the two cases");
  const left = page.getByRole("region", { name: "Agent A", exact: true });
  const right = page.getByRole("region", { name: "Agent B", exact: true });
  await expect(left.getByText("The cases give the same result.")).toBeVisible();
  await expect(right.getByText("Router reply: Compare the two cases")).toBeVisible();
  const wire = await (await response).text();
  const laneEvents = wire.split("\n").filter((line) => line.startsWith("data: "))
    .map((line) => JSON.parse(line.slice(6))).filter((event) => event.type === "lane");
  const summaries = laneEvents.filter(({ event }) => event.type === "reasoning_summary");
  expect(summaries.map(({ lane, event }) => [lane, event.text])).toEqual([
    [0, "Compare both cases"], [0, "Compare both cases before answering."],
  ]);
  const answer = laneEvents.findIndex(({ lane, event }) => lane === 0 && event.type === "delta");
  expect(answer).toBeGreaterThan(laneEvents.indexOf(summaries.at(-1)));
  expect(wire).not.toMatch(/Private reasoning fixture|Encrypted fixture|Legacy reasoning fixture|Private trace without a summary/);
  await page.reload();
  await left.getByRole("button", { name: /Activity Completed/ }).click();
  await right.getByRole("button", { name: /Activity Completed/ }).click();
  await expect(left.getByText("Compare both cases before answering.")).toBeVisible();
  await expect(right.getByText("Reasoning summary", { exact: true })).toHaveCount(0);

  const saved = await savedComparison(page);
  expect(saved.lanes[0].model_runs[0].steps?.[0].reasoning_summary).toBe("Compare both cases before answering.");
  expect(saved.lanes[1].model_runs[0].steps?.[0].reasoning_summary).toBeNull();
});

test("settles both saved runs when the comparison tab disconnects", async ({ page, context }) => {
  await page.goto("/compare");
  await setAgent(page, "Agent A", "test-stall");
  await setAgent(page, "Agent B", "test-stall");
  await sendToBoth(page, "Disconnect the paired reply");
  await expect(page.getByText("Waiting for Stop", { exact: true })).toHaveCount(2);
  const url = page.url();
  await page.close();
  const reopened = await context.newPage();
  await reopened.goto(url);
  await expect(reopened.getByText("Interrupted · test-stall", { exact: true })).toHaveCount(2);
  await setAgent(reopened, "Agent A", "deterministic");
  await setAgent(reopened, "Agent B", "deterministic-alt");
  await sendToBoth(reopened, "Continue the saved comparison");
  await expect(reopened.getByText("Completed · deterministic", { exact: true })).toBeVisible();
  await expect(reopened.getByText("Completed · deterministic-alt", { exact: true })).toBeVisible();
});

test("switches between the artifacts from the same turn and uses one lane on phones", async ({ page }) => {
  await page.goto("/compare");
  const left = page.getByRole("region", { name: "Agent A", exact: true });
  const right = page.getByRole("region", { name: "Agent B", exact: true });
  await sendToBoth(page, "Create an interactive sales dashboard");
  const open = left.getByRole("button", { name: "Open Sales dashboard preview" });
  await expect(right.getByRole("button", { name: "Open Sales dashboard preview" })).toBeVisible();
  await sendToBoth(page, "Create an interactive calculator");
  await expect(right.getByRole("button", { name: "Open Calculator preview" })).toBeVisible();
  await open.click();
  const dialog = page.getByRole("dialog", { name: "Comparison artifact preview" });
  const iframe = dialog.locator("iframe");
  const firstPath = await iframe.getAttribute("src");
  await expect(iframe).toHaveAttribute("sandbox", "allow-scripts");
  await dialog.getByRole("button", { name: "Agent B", exact: true }).click();
  await expect(iframe).not.toHaveAttribute("src", firstPath!);
  await expect(iframe.contentFrame().getByRole("heading", { name: "Sales dashboard" })).toBeVisible();
  await iframe.contentFrame().getByLabel("Region").selectOption("South");
  await expect(iframe.contentFrame().getByRole("row", { name: /Valley Store/ })).toBeVisible();
  await dialog.getByRole("button", { name: "Close artifact workspace" }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(left).toBeVisible();
  await expect(right).toBeHidden();
  await page.getByRole("group", { name: "Visible agent" }).getByRole("button", { name: "Agent B" }).click();
  await expect(right).toBeVisible();
  await expect(left).toBeHidden();
  await expect(page.getByRole("textbox", { name: "Message both agents" })).toBeVisible();
});

test("gives both lanes the same CSV attachment", async ({ page }) => {
  test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires local Docker and the sandbox image.");
  await page.goto("/compare");
  await page.getByLabel("Attach CSV").setInputFiles({
    name: "regions.csv", mimeType: "text/csv", buffer: Buffer.from("region\nEast\nWest\n"),
  });
  await sendToBoth(page, "Count the rows in the CSV");
  for (const name of ["Agent A", "Agent B"]) {
    await expect(page.getByRole("region", { name, exact: true }).getByText("CSV data rows: 2.")).toBeVisible();
  }
  const saved = await savedComparison(page);
  expect(saved.lanes.map((lane) => lane.csv_file?.filename)).toEqual(["regions.csv", "regions.csv"]);
});
