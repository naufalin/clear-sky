import { expect, test, type Page } from "@playwright/test";

import type { ArtifactVersion } from "../src/conversation";

test("creates, filters, and reopens an interactive HTML artifact", async ({ page }) => {
  await page.goto("/");
  const message = page.getByRole("textbox", { name: "Message" });
  await message.fill("Create an interactive sales dashboard");
  await page.getByRole("button", { name: "Send" }).click();
  const preview = page.getByRole("button", { name: "Open Sales dashboard preview" });
  await expect(preview).toBeVisible();
  await expect(message).toBeEnabled();
  await preview.click();

  const iframe = page.locator('iframe[title="Sales dashboard"]');
  const savedUrl = await iframe.getAttribute("src");
  expect(savedUrl).toMatch(/\/artifact-versions\/[0-9a-f-]+\/preview$/);
  const contents = iframe.contentFrame();
  await expect(contents.getByRole("row", { name: /Harbor Store/ })).toBeVisible();
  await contents.getByLabel("Region").selectOption("South");
  await expect(contents.getByRole("row", { name: /Harbor Store/ })).toBeHidden();
  await expect(contents.getByRole("row", { name: /Valley Store/ })).toBeVisible();

  await page.reload();
  await preview.click();
  await expect(iframe).toHaveAttribute("src", savedUrl!);
  await expect(contents.getByRole("heading", { name: "Sales dashboard" })).toBeVisible();
});

test("isolates scripts in the iframe and when the preview URL opens directly", async ({ page, context }) => {
  await page.goto("/");
  await page.getByRole("combobox", { name: "Model" }).selectOption("test-isolation");
  await page.getByRole("textbox", { name: "Message" }).fill("Create an isolation example");
  await page.getByRole("button", { name: "Send" }).click();
  await page.getByRole("button", { name: "Open Isolation check preview" }).click();

  const iframe = page.locator('iframe[title="Isolation check"]');
  await expect(iframe).toHaveAttribute("sandbox", "allow-scripts");
  const contents = iframe.contentFrame();
  await expect(contents.getByText("Origin: null", { exact: true })).toBeVisible();
  await expect(contents.getByText("Parent document blocked", { exact: true })).toBeVisible();
  await expect(contents.getByText("Storage blocked", { exact: true })).toBeVisible();
  await expect(contents.getByText("API fetch blocked", { exact: true })).toBeVisible();

  const path = await iframe.getAttribute("src");
  const direct = await context.newPage();
  await direct.goto(new URL(path!, page.url()).href);
  await expect(direct.getByText("Origin: null", { exact: true })).toBeVisible();
  await expect(direct.getByText("Storage blocked", { exact: true })).toBeVisible();
  const wrongConversation = path!.replace(
    /\/api\/conversations\/[^/]+\//, "/api/conversations/00000000-0000-4000-8000-000000000000/",
  );
  expect((await page.request.get(wrongConversation)).status()).toBe(404);
});

test("keeps a tool failure visible without an attachment", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("combobox", { name: "Model" }).selectOption("test-artifact-failure");
  await page.getByRole("textbox", { name: "Message" }).fill("Create a broken artifact");
  await page.getByRole("button", { name: "Send" }).click();
  const error = page.getByRole("alert").filter({ hasText: "Could not create the HTML artifact." });
  await expect(error).toBeVisible();
  await expect(page.getByRole("button", { name: /^Open .* preview$/ })).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "Message" })).toBeEnabled();

  await page.reload();
  await expect(error).toBeVisible();
  await expect(page.getByRole("button", { name: /^Open .* preview$/ })).toHaveCount(0);
  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  await expect(response).toBeOK();
  const saved = await response.json();
  expect(saved.messages).toMatchObject([{ role: "user", artifacts: [] }]);
  expect(saved.model_runs).toMatchObject([{ status: "failed", assistant_message_id: null }]);
});

test("loads libraries from default and configured hosts inside the sandbox", async ({ page }) => {
  const defaultScript = "https://cdn.jsdelivr.net/npm/dayjs@1.11.13/dayjs.min.js";
  const extraScript = "https://library-assets.example.test/formatter.js";
  const extraStyle = "https://library-assets.example.test/fixture.css";
  const unlistedScript = "https://unlisted.library-assets.example.test/formatter.js";
  const liveData = "https://cdn.jsdelivr.net/npm/dayjs@1.11.13/package.json";
  const assets = new Map([
    [defaultScript, {
      contentType: "application/javascript",
      body: 'globalThis.dayjs = (value) => ({ format: () => value === "2026-11-30" ? "30 Nov 2026" : value });',
    }],
    [extraScript, {
      contentType: "application/javascript",
      body: 'globalThis.formatLabel = (date) => "Report date " + date;',
    }],
    [extraStyle, {
      contentType: "text/css",
      body: "#result { color: rgb(20, 40, 60); }",
    }],
    [unlistedScript, {
      contentType: "application/javascript",
      body: "globalThis.unlistedLoaded = true;",
    }],
    [liveData, {
      contentType: "application/json",
      body: '{"name":"dayjs"}',
    }],
  ]);
  const loaded: string[] = [];
  for (const [url, body] of assets) {
    await page.route(url, async (route) => {
      loaded.push(url);
      await route.fulfill({ ...body, headers: { "Access-Control-Allow-Origin": "*" } });
    });
  }

  await page.goto("/");
  await page.getByRole("combobox", { name: "Model" }).selectOption("test-libraries");
  await page.getByRole("textbox", { name: "Message" }).fill("Create a date formatter using hosted libraries");
  await page.getByRole("button", { name: "Send" }).click();
  await page.getByRole("button", { name: "Open Hosted libraries preview" }).click();

  const frame = page.frameLocator('iframe[title="Hosted libraries"]');
  await expect(frame.getByText("Unlisted script blocked", { exact: true })).toBeVisible();
  await expect(frame.getByText("Live data blocked", { exact: true })).toBeVisible();
  await expect(frame.getByText("Conversation blocked", { exact: true })).toBeVisible();
  await frame.getByRole("button", { name: "Format date" }).click();
  await expect(frame.getByText("Report date 30 Nov 2026", { exact: true })).toHaveCSS("color", "rgb(20, 40, 60)");
  expect(loaded).toEqual(expect.arrayContaining([defaultScript, extraScript, extraStyle]));
  expect(loaded).not.toContain(unlistedScript);
  expect(loaded).not.toContain(liveData);
});

async function sendPrompt(page: Page, prompt: string) {
  const message = page.getByRole("textbox", { name: "Message" });
  await message.fill(prompt);
  await page.getByRole("button", { name: "Send" }).click();
  await expect(message).toBeEnabled();
}

async function savedArtifacts(page: Page): Promise<ArtifactVersion[]> {
  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  await expect(response).toBeOK();
  const saved = await response.json() as { messages: { artifacts: ArtifactVersion[] }[] };
  return saved.messages.flatMap((message) => message.artifacts);
}

test("revises the named dashboard and keeps the original versions after reload", async ({ page }) => {
  await page.goto("/");
  for (const prompt of [
    "Create an interactive sales dashboard",
    "Create an interactive calculator",
    "Add a date filter to the dashboard",
  ]) {
    await sendPrompt(page, prompt);
  }

  const dashboardV2 = page.getByRole("region", { name: "Sales dashboard version 2" });
  const dashboardV1 = page.getByRole("region", { name: "Sales dashboard version 1" });
  const calculatorV1 = page.getByRole("region", { name: "Calculator version 1" });
  await expect(page.getByRole("region", { name: "Calculator version 2" })).toHaveCount(0);
  await page.reload();

  await dashboardV1.getByRole("button", { name: "Open Sales dashboard preview" }).click();
  const original = dashboardV1.frameLocator("iframe");
  await expect(original.getByRole("row", { name: /Harbor Store/ })).toBeVisible();
  await expect(original.getByLabel("Date")).toHaveCount(0);
  await dashboardV1.getByRole("button", { name: "Close Sales dashboard preview" }).click();

  await calculatorV1.getByRole("button", { name: "Open Calculator preview" }).click();
  const calculator = calculatorV1.frameLocator("iframe");
  await calculator.getByLabel("First number").fill("3");
  await calculator.getByLabel("Second number").fill("4");
  await calculator.getByRole("button", { name: "Add" }).click();
  await expect(calculator.getByText("Sum: 7", { exact: true })).toBeVisible();
  await calculatorV1.getByRole("button", { name: "Close Calculator preview" }).click();

  await dashboardV2.getByRole("button", { name: "Open Sales dashboard preview" }).click();
  const revised = dashboardV2.frameLocator("iframe");
  await revised.getByLabel("Date").selectOption("2026-11-30");
  await expect(revised.getByRole("row", { name: /Harbor Store/ })).toBeHidden();
  await expect(revised.getByRole("row", { name: /Valley Store/ })).toBeVisible();

  const [initial, second, revision] = await savedArtifacts(page);
  expect(revision.artifact_id).toBe(initial.artifact_id);
  expect(revision.id).not.toBe(initial.id);
  expect(revision.version).toBe(2);
  expect(second.artifact_id).not.toBe(initial.artifact_id);
  expect(second.version).toBe(1);
});

test("asks which artifact to revise before saving and accepts an explicit selection", async ({ page }) => {
  await page.goto("/");
  await sendPrompt(page, "Create an interactive sales dashboard");
  await sendPrompt(page, "Create an interactive calculator");
  const original = await savedArtifacts(page);

  await sendPrompt(page, "Add a date filter");
  await expect(page.getByText("Which artifact should I revise?", { exact: false })).toBeVisible();
  expect(await savedArtifacts(page)).toEqual(original);

  await page.getByRole("button", { name: "Revise Sales dashboard", exact: true }).click();
  await expect(page.getByText("Revising Sales dashboard", { exact: true })).toBeVisible();
  await sendPrompt(page, "Add the date filter");
  await expect(page.getByRole("region", { name: "Sales dashboard version 2" })).toBeVisible();
  const saved = await savedArtifacts(page);
  expect(saved.slice(0, 2)).toEqual(original);
  expect(saved[2]).toMatchObject({ artifact_id: original[0].artifact_id, version: 2 });
});

test("keeps earlier versions on failure and rejects targets from another conversation", async ({ page }) => {
  await page.goto("/");
  await sendPrompt(page, "Create an interactive sales dashboard");
  const original = await savedArtifacts(page);
  const sourceUrl = page.url();

  await page.getByRole("combobox", { name: "Model" }).selectOption("test-revision-failure");
  await sendPrompt(page, "Add a date filter to the dashboard");
  const error = page.getByRole("alert").filter({ hasText: "Could not revise the HTML artifact." });
  await expect(error).toBeVisible();
  expect(await savedArtifacts(page)).toEqual(original);

  await page.getByRole("link", { name: "New conversation" }).click();
  await sendPrompt(page, "Start a separate conversation");
  const other = new URL(page.url()).searchParams.get("conversation");
  const rejected = await page.request.post("/api/conversations/stream", {
    data: {
      conversation_id: other,
      content: "Edit the other dashboard",
      revision_artifact_id: original[0].artifact_id,
    },
  });
  expect(rejected.status()).toBe(404);
  await page.getByRole("combobox", { name: "Model" }).selectOption("test-foreign-revision");
  await sendPrompt(page, original[0].artifact_id);
  await expect(error).toBeVisible();
  expect(await savedArtifacts(page)).toEqual([]);

  await page.goto(sourceUrl);
  await expect(error).toBeVisible();
  expect(await savedArtifacts(page)).toEqual(original);
  await page.getByRole("button", { name: "Open Sales dashboard preview" }).click();
  await expect(page.frameLocator("iframe").getByRole("heading", { name: "Sales dashboard" })).toBeVisible();
});

test("gates mistaken creation calls on edit requests and remembers clarification after reload", async ({ page }) => {
  await page.goto("/");
  await sendPrompt(page, "Create an interactive sales dashboard");
  await sendPrompt(page, "Create an interactive calculator");
  const original = await savedArtifacts(page);
  const model = page.getByRole("combobox", { name: "Model" });

  await sendPrompt(page, "What does the Sales dashboard show?");
  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  await expect(response).toBeOK();
  const saved = await response.json();
  expect(saved.model_runs.at(-1).settings).not.toHaveProperty("revision_source_version_id");

  await model.selectOption("test-ordinary-answer");
  await sendPrompt(page, "Sort the numbers 3, 1, and 2");
  await expect(page.getByText("1, 2, 3", { exact: true })).toBeVisible();
  expect(await savedArtifacts(page)).toEqual(original);

  await model.selectOption("test-wrong-create");
  await sendPrompt(page, "Add a date filter to the dashboard");
  await expect(page.getByRole("alert").filter({ hasText: "Could not revise the HTML artifact." })).toBeVisible();
  expect(await savedArtifacts(page)).toEqual(original);

  await sendPrompt(page, "Add a date filter");
  await expect(page.getByText("Which artifact should I revise?", { exact: false })).toBeVisible();
  expect(await savedArtifacts(page)).toEqual(original);
  await page.reload();

  await model.selectOption("deterministic");
  await sendPrompt(page, "The dashboard");
  const revised = await savedArtifacts(page);
  expect(revised.slice(0, 2)).toEqual(original);
  expect(revised[2]).toMatchObject({ artifact_id: original[0].artifact_id, version: 2 });

  await model.selectOption("test-wrong-create");
  await sendPrompt(page, "Create a new artifact inspired by the Sales dashboard");
  const created = await savedArtifacts(page);
  expect(created.slice(0, 3)).toEqual(revised);
  expect(created[3].artifact_id).not.toBe(original[0].artifact_id);
  expect(created[3].version).toBe(1);
});
