import { expect, test } from "@playwright/test";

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
