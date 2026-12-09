import { expect, test, type Page } from "@playwright/test";
import { browserPassword } from "./browser-auth";
import { selectModel } from "./model-picker";

const endpoint = "https://learn.microsoft.com/api/mcp";
const prompt = "Look up how to roll back a slot swap";

async function addFixtureServer(page: Page, name: string) {
  const response = await page.request.post("/api/mcp-servers", {
    headers: { Origin: new URL(page.url()).origin },
    data: { name, endpoint, bearer_token: "fixture-mcp-token", tools: ["microsoft_docs_search"] },
  });
  await expect(response).toBeOK();
}

test("the owner can discover, select, and use MCP tools in Chat", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "MCP servers" }).click();
  await page.getByRole("button", { name: "Add MCP server" }).click();
  await page.getByRole("button", { name: "Use Microsoft Learn" }).click();
  await expect(page.getByLabel("Streamable HTTP endpoint")).toHaveValue(endpoint);
  await page.getByLabel("Bearer token").fill("fixture-mcp-token");
  await page.getByRole("button", { name: "Test connection" }).click();
  await expect(page.getByRole("checkbox", { name: "unselected_tool" })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "write_tool" })).toHaveCount(0);
  await page.getByRole("checkbox", { name: /microsoft_docs_search/ }).check();
  await page.getByRole("button", { name: "Save server" }).click();
  await expect(page.getByRole("heading", { name: "Microsoft Learn" })).toBeVisible();
  await expect(page.getByText("Bearer token saved")).toBeVisible();
  expect(await (await page.request.get("/api/mcp-servers")).text()).not.toContain("fixture-mcp-token");
  await page.getByRole("button", { name: "Edit Microsoft Learn" }).click();
  await expect(page.getByLabel("Bearer token")).toHaveValue("");
  await page.getByRole("button", { name: "Test connection" }).click();
  await expect(page.getByRole("checkbox", { name: "unselected_tool" })).toBeVisible();
  await page.getByRole("button", { name: "Save server" }).click();

  await page.getByRole("link", { name: "Chat" }).click();
  await selectModel(page, "subq-savant-latest");
  const tools = page.getByLabel("MCP tools");
  await tools.selectOption({ label: "Microsoft Learn" });
  await page.getByRole("textbox", { name: "Message", exact: true }).fill(prompt);
  await page.getByRole("button", { name: "Send", exact: true }).click();

  const source = page.getByRole("link", { name: "Microsoft Learn", exact: true });
  await expect(source).toHaveAttribute("href", /learn\.microsoft\.com\/azure\/app-service\//);
  const activity = page.getByRole("region", { name: "Run activity" });
  const toggle = activity.getByRole("button", { name: /Activity/ });
  await expect(toggle).toContainText("Completed");
  await toggle.click();
  const step = activity.getByRole("listitem").filter({ hasText: "Microsoft Learn · microsoft_docs_search" });
  await expect(step).toContainText(/Completed · \d+\s*(?:ms|s)/);
  await expect(activity.getByText("Reply from MCP result", { exact: true })).toBeVisible();

  await page.reload();
  await expect(tools.locator("option:checked")).toHaveText("Microsoft Learn");
  await expect(source).toBeVisible();
  await page.getByRole("region", { name: "Run activity" }).getByRole("button", { name: /Activity/ }).click();
  await expect(step).toBeVisible();

  await tools.selectOption("");
  await page.getByRole("textbox", { name: "Message", exact: true }).fill(prompt);
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText(`Custom reply: ${prompt}`, { exact: true })).toBeVisible();
});

test("an invited account cannot manage or select an MCP server", async ({ page }) => {
  await page.context().clearCookies();
  await page.goto("/");
  const headers = { Origin: new URL(page.url()).origin };
  await expect(await page.request.post("/api/session", {
    headers, data: { username: "playwright-guest", password: browserPassword },
  })).toBeOK();
  await page.goto("/");
  await expect(page.getByRole("link", { name: "MCP servers" })).toHaveCount(0);
  expect((await page.request.get("/api/mcp-servers")).status()).toBe(403);
  expect((await page.request.post("/api/mcp-servers/test", { headers, data: { endpoint } })).status()).toBe(403);
  expect((await page.request.post("/api/conversations/stream", {
    headers,
    data: { content: prompt, provider: "subq", model: "subq-savant-latest", mcp_server_id: "71405542-99bb-4dae-9aa8-7542ed4709f1" },
  })).status()).toBe(403);
  await page.goto("/compare");
  await page.getByRole("button", { name: "Agent B settings" }).click();
  await expect(page.getByRole("dialog", { name: "Agent B settings" }).getByLabel("MCP tools")).toHaveCount(0);
  expect((await page.request.post("/api/comparisons/stream", {
    headers,
    data: {
      content: prompt,
      agents: [
        { provider: "deterministic", model: "deterministic" },
        { provider: "subq", model: "subq-savant-latest", mcp_server_id: "71405542-99bb-4dae-9aa8-7542ed4709f1" },
      ],
    },
  })).status()).toBe(403);
});

test("Compare keeps MCP tools and activity in the selected lane", async ({ page }) => {
  const serverName = "Learn for Compare";
  await page.goto("/compare");
  await addFixtureServer(page, serverName);
  await page.reload();
  const left = page.getByRole("region", { name: "Agent A", exact: true });
  const right = page.getByRole("region", { name: "Agent B", exact: true });
  await left.getByRole("button", { name: "Agent A settings" }).click();
  const settings = page.getByRole("dialog", { name: "Agent A settings" });
  await selectModel(page, "subq-savant-latest", settings);
  await settings.getByLabel("MCP tools").selectOption({ label: serverName });
  await settings.getByRole("button", { name: "Save settings" }).click();

  await right.getByRole("button", { name: "Agent B settings" }).click();
  const otherSettings = page.getByRole("dialog", { name: "Agent B settings" });
  await selectModel(page, "subq-savant-latest", otherSettings);
  await expect(otherSettings.getByLabel("MCP tools")).toHaveValue("");
  await otherSettings.getByRole("button", { name: "Save settings" }).click();

  await page.getByRole("textbox", { name: "Message both agents" }).fill(prompt);
  await page.getByRole("button", { name: "Send to both" }).click();
  await expect(left.getByRole("link", { name: "Microsoft Learn", exact: true })).toBeVisible();
  await expect(right.getByText(`Custom reply: ${prompt}`, { exact: true })).toBeVisible();

  await page.reload();
  await expect(left.getByText(`MCP · ${serverName}`, { exact: true })).toBeVisible();
  await left.getByRole("button", { name: /Activity/ }).click();
  await expect(left.getByRole("listitem").filter({ hasText: `${serverName} · microsoft_docs_search` }))
    .toContainText(/Completed · \d+\s*(?:ms|s)/);
  await right.getByRole("button", { name: /Activity/ }).click();
  await expect(right.getByText(/microsoft_docs_search/)).toHaveCount(0);

  await page.route("**/api/mcp-servers", (route) => route.fulfill({ status: 503 }));
  await page.reload();
  await left.getByRole("button", { name: "Agent A settings" }).click();
  await expect(settings.getByRole("status")).toHaveText("Could not load MCP servers.");
  await expect(settings.getByLabel("MCP tools").locator("option:checked")).toHaveText("Saved MCP server");
  await settings.getByRole("button", { name: "Save settings" }).click();
  await page.getByRole("textbox", { name: "Message both agents" }).fill(prompt);
  await page.getByRole("button", { name: "Send to both" }).click();
  await expect(left.getByRole("link", { name: "Microsoft Learn", exact: true })).toHaveCount(2);
  await expect(right.getByText(`Custom reply: ${prompt}`, { exact: true })).toHaveCount(2);
});

test("Compare retries only the failed MCP lane with its saved model and server", async ({ page }) => {
  const serverName = "Learn for retry";
  const message = `Check MCP lane retry ${Date.now()}`;
  await page.goto("/compare");
  await addFixtureServer(page, serverName);
  await page.reload();
  const left = page.getByRole("region", { name: "Agent A", exact: true });
  const right = page.getByRole("region", { name: "Agent B", exact: true });
  const settings = page.getByRole("dialog", { name: "Agent B settings" });
  await right.getByRole("button", { name: "Agent B settings" }).click();
  await selectModel(page, "subq-savant-latest", settings);
  await settings.getByLabel("MCP tools").selectOption({ label: serverName });
  await settings.getByRole("button", { name: "Save settings" }).click();
  await page.getByRole("textbox", { name: "Message both agents" }).fill(message);
  await page.getByRole("button", { name: "Send to both" }).click();
  const leftReply = left.getByText(`You said: ${message}`, { exact: true });
  await expect(leftReply).toBeVisible();
  const toolStep = right.getByRole("listitem").filter({ hasText: `${serverName} · microsoft_docs_search` });
  await expect(toolStep).toContainText("Failed");
  await expect(toolStep.getByRole("alert")).toHaveText("The MCP server reported a tool error.");
  await expect(page.getByRole("button", { name: "Stop both" })).toHaveCount(0);

  await right.getByRole("button", { name: "Agent B settings" }).click();
  await settings.getByLabel("MCP tools").selectOption("");
  await selectModel(page, "deterministic", settings);
  await settings.getByRole("button", { name: "Save settings" }).click();
  await right.getByRole("button", { name: "Retry Agent B" }).click();
  await expect(right.getByRole("link", { name: "Microsoft Learn", exact: true })).toBeVisible();
  await expect(leftReply).toHaveCount(1);
  await expect(left.getByRole("button", { name: /Activity/ })).toHaveCount(1);
});
