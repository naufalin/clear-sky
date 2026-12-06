import { expect, test, type Page } from "@playwright/test";

async function send(page: Page, text: string) {
  const composer = page.getByRole("textbox", { name: "Message" });
  await composer.fill(text);
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(composer).toBeEnabled();
}

test("fills the viewport and keeps composers readable on wide screens", async ({ page }) => {
  const views = [
    { route: "/", workspace: ".workspace-layout" },
    { route: "/compare", workspace: ".compare-workspace" },
  ];
  const viewports = [{ width: 1920, height: 1080 }, { width: 390, height: 844 }];

  for (const { route, workspace } of views) {
    await page.goto(route);
    for (const viewport of viewports) {
      await page.setViewportSize(viewport);
      const app = await page.locator(".app").boundingBox();
      expect(app).toEqual({ x: 0, y: 0, ...viewport });
      const panel = await page.locator(workspace).boundingBox();
      expect(panel?.x).toBe(0);
      expect(panel?.width).toBe(viewport.width);
      expect(panel && panel.y + panel.height).toBeCloseTo(viewport.height);
      const composer = await page.locator(".composer").boundingBox();
      expect(composer?.width).toBeLessThan(Math.min(viewport.width, 800));
    }
  }
});

test("centers the new-chat composer and docks it after the first reply", async ({ page }) => {
  const composer = page.locator(".composer");
  const workspace = page.getByRole("main");

  for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    await page.goto("/");
    const heading = page.getByRole("heading", { name: "What are you working on?" });
    await expect(heading).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Message" })).toBeEnabled();
    const panel = (await workspace.boundingBox())!;
    const box = (await composer.boundingBox())!;
    expect(box.x + box.width / 2).toBeCloseTo(panel.x + panel.width / 2, 0);
    expect(Math.abs(box.y + box.height / 2 - (panel.y + panel.height / 2))).toBeLessThan(90);
    await expect(workspace.getByRole("combobox", { name: "Appearance" })).toHaveCount(0);
  }

  await send(page, "Check the docked composer");
  await expect(page.getByRole("log").getByText("You said: Check the docked composer")).toBeVisible();
  const box = (await composer.boundingBox())!;
  expect(844 - box.y - box.height).toBeLessThan(32);
});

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
  await expect(history.getByText("No matching conversations.", { exact: true })).toBeVisible();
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
  await expect(page.getByRole("heading", { name: title, exact: true })).toBeVisible();
  await page.reload();
  await expect(history.getByRole("link", { name: title })).toBeVisible();
  await send(page, "What reference did I give you?");
  await expect(page.getByRole("log").getByText(`Earlier you said: Keep reference ${reference} ready`, { exact: false }))
    .toBeVisible();
});

test("copies a prompt, Markdown reply, and fenced code and reuses the prompt", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/");
  const prompt = "Show this:\n\n## Workspace result\n\n```ts\nconst score = 42;\n```";
  await send(page, prompt);
  const log = page.getByRole("log");
  await expect(log.getByRole("heading", { name: "Workspace result" })).toBeVisible();
  const copyMessage = log.getByRole("button", { name: "Copy message" });
  await copyMessage.press("Enter");
  await expect(copyMessage).toHaveAttribute("title", "Copied");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(prompt);
  const copyReply = log.getByRole("button", { name: "Copy reply" });
  await copyReply.click();
  await expect(copyReply).toHaveAttribute("title", "Copied");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(`You said: ${prompt}`);
  await log.getByRole("button", { name: "Copy code" }).click();
  await expect(log.getByRole("button", { name: "Copied" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("const score = 42;");

  const composer = page.getByRole("textbox", { name: "Message" });
  await composer.fill("Keep this draft");
  await log.getByRole("button", { name: "Reuse prompt" }).press("Enter");
  await expect(composer).toHaveValue(`Keep this draft\n\n${prompt}`);
  await expect(composer).toBeFocused();
  await expect(log.getByRole("article")).toHaveCount(2);
});

test("remembers the desktop sidebar choice and keeps the artifact open", async ({ page }) => {
  await page.goto("/");
  await send(page, "Create an interactive sales dashboard");
  const history = page.getByRole("complementary", { name: "Conversation history" });
  const show = page.getByRole("button", { name: "Show sidebar" });
  const hide = history.getByRole("button", { name: "Hide sidebar" });
  const artifact = page.getByRole("region", { name: "Artifact workspace" });
  const region = artifact.frameLocator("iframe").getByLabel("Region");
  const message = page.getByRole("textbox", { name: "Message" });

  await region.selectOption("South");
  await message.fill("Keep this draft");
  await hide.click();
  await expect(history).toBeHidden();
  await expect(show).toBeFocused();
  await expect(region).toHaveValue("South");
  await expect(message).toHaveValue("Keep this draft");

  await page.reload();
  await expect(history).toBeHidden();
  await show.click();
  await expect(hide).toBeFocused();
  await page.reload();
  await expect(history).toBeVisible();
});

test("opens and dismisses the conversation sidebar as a phone drawer", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/");
  const show = page.getByRole("button", { name: "Show sidebar" });
  const history = page.getByRole("complementary", { name: "Conversation history" });
  const transitions = await page.locator("#conversation-history").evaluateHandle((drawer) => {
    const properties: string[] = [];
    drawer.addEventListener("transitionrun", (event) => {
      if (event.target === drawer && event instanceof TransitionEvent) properties.push(event.propertyName);
    });
    return properties;
  });

  await expect(history).toBeHidden();
  await show.click();
  await expect.poll(() => transitions.jsonValue()).toContain("transform");
  await expect(history.getByRole("button", { name: "Hide sidebar" })).toBeFocused();
  await history.getByRole("searchbox").focus();
  await page.keyboard.press("Escape");
  await expect(show).toBeFocused();
  await expect(history).toBeHidden();

  await show.click();
  await page.getByRole("button", { name: "Dismiss sidebar" }).click({ position: { x: 365, y: 200 } });
  await expect(show).toBeFocused();
  await expect(history).toBeHidden();

  await show.press("Enter");
  await expect(history).toHaveCSS("transition-duration", "0s");
  await expect(history.getByRole("button", { name: "Hide sidebar" })).toBeFocused();
  await page.keyboard.press("Escape");

  await page.emulateMedia({ reducedMotion: "reduce" });
  await show.click();
  await expect.poll(() => transitions.jsonValue()).toContain("opacity");
  await expect(history).toHaveCSS("transform", "none");
  await expect(history.getByRole("button", { name: "Hide sidebar" })).toBeFocused();
  await page.keyboard.press("Escape");

  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(history).toBeVisible();
});

test("follows the system appearance and keeps an explicit choice after reload", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/");
  const appearance = page.getByRole("combobox", { name: "Appearance" });
  const workspace = page.locator(".workspace-layout");

  await expect(appearance).toHaveValue("system");
  await expect(workspace).toHaveCSS("background-color", "rgb(17, 29, 44)");
  await appearance.selectOption("light");
  await expect(workspace).toHaveCSS("background-color", "rgb(248, 251, 254)");
  await page.reload();
  await expect(appearance).toHaveValue("light");
  await expect(workspace).toHaveCSS("background-color", "rgb(248, 251, 254)");

  await page.emulateMedia({ colorScheme: "light" });
  await appearance.selectOption("dark");
  await page.reload();
  await expect(appearance).toHaveValue("dark");
  await expect(workspace).toHaveCSS("background-color", "rgb(17, 29, 44)");

  await appearance.selectOption("system");
  await expect(workspace).toHaveCSS("background-color", "rgb(248, 251, 254)");
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(workspace).toHaveCSS("background-color", "rgb(17, 29, 44)");
});

test("changes appearance without resetting the draft or artifact preview", async ({ page }) => {
  await page.goto("/");
  await send(page, "Create an interactive sales dashboard");
  const frame = page.getByRole("region", { name: "Artifact workspace" }).frameLocator("iframe");
  const region = frame.getByLabel("Region");
  const message = page.getByRole("textbox", { name: "Message" });

  await region.selectOption("South");
  await message.fill("Keep this draft");
  await page.getByRole("combobox", { name: "Appearance" }).selectOption("dark");
  await expect(region).toHaveValue("South");
  await expect(message).toHaveValue("Keep this draft");
  const artifactUsesDark = await frame.locator("html").evaluate(() => matchMedia("(prefers-color-scheme: dark)").matches);
  expect(artifactUsesDark).toBe(false);
});
