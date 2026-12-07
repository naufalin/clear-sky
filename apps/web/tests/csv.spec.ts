import { expect, test } from "@playwright/test";
import { selectModel } from "./model-picker";
import { readFileSync } from "node:fs";
import { browserPassword } from "./browser-auth";

interface CsvEvalFixture {
  id: string;
  csv_attachment: { filename: string; content: string };
  messages: [{ content: string }];
  expected: { row_count: number };
}

const csvEvalFixtures = readFileSync(new URL("../../../evals/csv-artifact-v1.jsonl", import.meta.url), "utf8")
  .trim().split("\n").slice(1).map((line) => JSON.parse(line) as CsvEvalFixture);

test("downloads a generated CSV from a saved chat and checks its ownership", async ({ page, playwright }) => {
  test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires local Docker and the CSV sandbox image.");
  await page.goto("/");
  await page.getByRole("textbox", { name: "Message" }).fill("Generate a sample CSV");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const link = page.getByRole("link", { name: "Download sample.csv", exact: true });
  await expect(link).toBeVisible();
  await expect(page.getByRole("region", { name: "Artifact workspace" })).toHaveCount(0);
  await page.reload();
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect(download.suggestedFilename()).toBe("sample.csv");
  expect(readFileSync(await download.path(), "utf8")).toBe("product,units\r\nNotebook,12\r\nPencil,18\r\n");
  const path = (await link.getAttribute("href"))!;
  expect((await page.request.get(path.replace(/download$/, "preview"))).status()).toBe(404);

  const origin = new URL(page.url()).origin;
  const guest = await playwright.request.newContext({ baseURL: origin, storageState: { cookies: [], origins: [] } });
  try {
    expect((await guest.get(path)).status()).toBe(401);
    await expect(await guest.post("/api/session", {
      headers: { Origin: origin }, data: { username: "playwright-guest", password: browserPassword },
    })).toBeOK();
    expect((await guest.get(path)).status()).toBe(404);
  } finally {
    await guest.dispose();
  }
});

for (const fixture of csvEvalFixtures) {
  test(`${fixture.id} reveals the expected count in the preview`, async ({ page }) => {
    test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires local Docker and the CSV sandbox image.");
    await page.goto("/");
    await page.getByLabel("Attach CSV").setInputFiles({
      name: fixture.csv_attachment.filename,
      mimeType: "text/csv",
      buffer: Buffer.from(fixture.csv_attachment.content),
    });
    await page.getByRole("textbox", { name: "Message" }).fill(fixture.messages[0].content);
    await page.getByRole("button", { name: "Send" }).click();

    const preview = page.getByRole("region", { name: "Artifact workspace" }).frameLocator("iframe");
    const reveal = preview.getByRole("button", { name: "Show row count" });
    await expect(reveal).toBeVisible({ timeout: 15_000 });
    const count = preview.getByText(`${fixture.expected.row_count} data rows`, { exact: true });
    await expect(count).toBeHidden();
    await reveal.click();
    await expect(count).toBeVisible();
  });
}

test("opens an interactive artifact computed from an attached CSV in one turn", async ({ page }) => {
  test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires local Docker and the CSV sandbox image.");
  await page.goto("/");
  await page.getByLabel("Attach CSV").setInputFiles({
    name: "sales.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("region,amount\nEast,11\nWest,23\nEast,7\n"),
  });
  await page.getByRole("textbox", { name: "Message" }).fill("Create an interactive CSV row count");
  let events: Array<{ type: string; action?: string; run_id: string }> = [];
  await page.route("**/api/conversations/stream", async (route) => {
    const response = await route.fetch();
    events = (await response.text()).split("\n")
      .filter((line) => line.startsWith("data: ")).map((line) => JSON.parse(line.slice(6)));
    await route.fulfill({ response });
  });
  await page.getByRole("button", { name: "Send" }).click();

  const workspace = page.getByRole("region", { name: "Artifact workspace" });
  const preview = workspace.frameLocator("iframe");
  await expect(preview.getByRole("heading", { name: "CSV row count" })).toBeVisible({ timeout: 15_000 });
  await expect(preview.getByText("3 data rows")).toBeHidden();
  await preview.getByRole("button", { name: "Show row count" }).click();
  await expect(preview.getByText("3 data rows")).toBeVisible();

  expect(events.filter((event) => event.type === "tool_started").map((event) => event.action))
    .toEqual(["analyze_csv", "create"]);
  expect(events.every((event) => event.run_id === events[0].run_id)).toBe(true);
  expect(events.at(-1)).toMatchObject({ type: "completed", message: { artifacts: [{ title: "CSV row count" }] } });

  await page.reload();
  await page.getByText("Completed · deterministic", { exact: true }).click();
  const steps = page.getByRole("list", { name: "Run steps" }).getByRole("listitem");
  await expect(steps).toHaveCount(3);
  await expect(steps.nth(0)).toContainText(/Model request\s*Completed · [\d,.]+ ms/);
  await expect(steps.nth(1)).toContainText(/Python execution\s*Completed · [\d,.]+ ms/);
  await expect(steps.nth(2)).toContainText(/HTML request\s*Completed · [\d,.]+ ms/);
  await steps.nth(1).getByText("Python details", { exact: true }).click();
  await expect(steps.nth(1).getByLabel("Python code")).toContainText("csv.DictReader");
  await expect(steps.nth(1).getByLabel("Computed JSON")).toHaveText('{"row_count":3}');
  const originalLink = page.getByRole("link", { name: "Open CSV row count · Version 1", exact: true }).first();
  const originalPath = await originalLink.getAttribute("href");
  expect(originalPath).toMatch(/\/artifact-versions\/[0-9a-f-]+\/preview$/);
  await originalLink.click();
  await expect(workspace.locator("iframe")).toHaveAttribute("src", originalPath!);
  await preview.getByRole("button", { name: "Show row count" }).click();
  await expect(preview.getByText("3 data rows")).toBeVisible();

  await page.getByRole("textbox", { name: "Message" }).fill("Make an interactive page from the attached file.");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("button", { name: "Open CSV row count preview" })).toHaveCount(2);
  expect(events.filter((event) => event.type === "tool_started").map((event) => event.action))
    .toEqual(["analyze_csv", "create"]);
  await expect(workspace.locator("iframe")).not.toHaveAttribute("src", originalPath!);
  await originalLink.click();
  await expect(workspace.locator("iframe")).toHaveAttribute("src", originalPath!);
});

test("analyzes an attached CSV again after reopening the conversation", async ({ page }) => {
  test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires local Docker and the CSV sandbox image.");
  await page.goto("/");
  const file = { name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from("region,amount\nEast,11\nWest,23\n") };
  const message = page.getByRole("textbox", { name: "Message" });
  const send = page.getByRole("button", { name: "Send" });
  const answer = page.getByText("CSV data rows: 2.", { exact: true });

  await message.fill("Create an interactive sales dashboard");
  await send.click();
  await expect(page.getByText("Completed · deterministic", { exact: true })).toBeVisible();
  await page.getByLabel("Attach CSV").setInputFiles(file);
  await expect(page.getByText("CSV · sales.csv", { exact: true })).toBeVisible();
  await message.fill("Sort the CSV by the amount column.");
  await send.click();
  await expect(answer).toHaveCount(1, { timeout: 15_000 });
  await expect(page.getByText("CSV attached · sales.csv", { exact: true })).toBeVisible();
  await expect(message).toBeEnabled();

  await page.reload();
  await expect(page.getByText("CSV attached · sales.csv", { exact: true })).toBeVisible();
  await message.fill("Filter the CSV by region.");
  await send.click();
  await expect(answer).toHaveCount(2, { timeout: 15_000 });
  await expect(message).toBeEnabled();

  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  await expect(response).toBeOK();
  expect((await response.json()).csv_file).toEqual({ filename: file.name, size_bytes: file.buffer.length });

  const replacement = await page.request.post("/api/conversations/stream", {
    headers: { Origin: new URL(page.url()).origin },
    data: { conversation_id: id, content: "Replace the file.", csv_attachment: { filename: "other.csv", content: "name\nA\n" } },
  });
  expect(replacement.status()).toBe(409);
});

test("retries a failed HTML step with the saved CSV result", async ({ page }) => {
  test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires local Docker and the CSV sandbox image.");
  await page.goto("/");
  const retry = page.getByRole("button", { name: "Retry failed turn" });
  await selectModel(page, "test-csv-html-failure");
  await page.getByLabel("Attach CSV").setInputFiles({
    name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from("region,amount\nEast,11\nWest,23\n"),
  });
  await page.getByRole("textbox", { name: "Message" }).fill("Create an interactive CSV row count");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(retry).toBeEnabled({ timeout: 15_000 });
  await page.reload();

  await retry.click();
  await expect(page.getByText("Failed · test-csv-html-failure", { exact: true })).toHaveCount(2);
  await selectModel(page, "deterministic");
  await retry.click();
  const preview = page.getByRole("region", { name: "Artifact workspace" }).frameLocator("iframe");
  await preview.getByRole("button", { name: "Show row count" }).click();
  await expect(preview.getByText("2 data rows")).toBeVisible();
  await page.getByText("Completed · deterministic", { exact: true }).click();
  await page.getByText("Reused Python result", { exact: true }).filter({ visible: true }).click();
  await expect(page.getByLabel("Computed JSON")).toHaveText('{"row_count":2}');

  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  await expect(response).toBeOK();
  const { messages, model_runs: runs } = await response.json();
  expect(messages.map((message: { role: string }) => message.role)).toEqual(["user", "assistant"]);
  expect(messages[1].artifacts).toHaveLength(1);
  expect(runs.map((run: { steps: Array<{ kind: string }> }) => run.steps.map((step) => step.kind))).toEqual([
    ["model_request", "python_execution", "html_request"], ["html_request"], ["html_request"],
  ]);
  expect(runs[2].settings.csv_result_run_id).toBe(runs[0].id);

  const duplicate = await page.request.post(`/api/model-runs/${runs[1].id}/retry`, { headers: { Origin: new URL(page.url()).origin }, data: {} });
  expect(duplicate.status()).toBe(409);
});
