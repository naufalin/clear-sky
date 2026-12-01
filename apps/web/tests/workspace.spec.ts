import { expect, test, type Page } from "@playwright/test";

async function send(page: Page, text: string) {
  const composer = page.getByRole("textbox", { name: "Message" });
  await composer.fill(text);
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(composer).toBeEnabled();
}

test("finds, renames, and resumes a saved conversation from the workspace", async ({ page }) => {
  const reference = `workspace-${crypto.randomUUID().slice(0, 8)}%`;
  const title = `Dashboard ${reference}`;
  await page.goto("/");
  await send(page, "Create an interactive sales dashboard");
  await send(page, `Keep reference ${reference} ready`);
  const previousUrl = page.url();

  await page.goto("/");
  const history = page.getByRole("complementary", { name: "Conversation history" });
  await history.getByRole("searchbox").fill(`no-match-${reference}`);
  await expect(history.getByRole("status")).toHaveText("No matching conversations.");
  await history.getByRole("searchbox").fill(reference);
  const saved = history.getByRole("link", { name: "Create an interactive sales dashboard" });
  await expect(saved).toBeVisible();
  await saved.click();
  await expect(page).toHaveURL(previousUrl);
  await expect(page.getByRole("button", { name: "Open Sales dashboard preview" })).toBeVisible();

  const activeRow = history.getByRole("listitem").filter({ has: page.locator('a[aria-current="page"]') });
  await activeRow.getByRole("button", { name: "Rename Create an interactive sales dashboard" }).click();
  await history.getByRole("textbox", { name: "Conversation title" }).fill(title);
  await history.getByRole("button", { name: "Save title" }).click();
  await expect(history.getByRole("link", { name: title })).toHaveAttribute("aria-current", "page");
  await page.reload();
  await expect(history.getByRole("link", { name: title })).toBeVisible();
  await send(page, "What reference did I give you?");
  await expect(page.getByRole("log").getByText(`Earlier you said: Keep reference ${reference} ready`, { exact: false }))
    .toBeVisible();
});

test("renders assistant Markdown and copies fenced code", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/");
  await send(page, "Show this:\n\n## Workspace result\n\n```ts\nconst score = 42;\n```");
  const log = page.getByRole("log");
  await expect(log.getByRole("heading", { name: "Workspace result" })).toBeVisible();
  await log.getByRole("button", { name: "Copy code" }).click();
  await expect(log.getByRole("button", { name: "Copied" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("const score = 42;");
});
