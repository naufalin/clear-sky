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
