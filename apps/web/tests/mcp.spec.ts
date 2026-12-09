import { expect, test } from "@playwright/test";
import { browserPassword } from "./browser-auth";
import { selectModel } from "./model-picker";

const endpoint = "https://learn.microsoft.com/api/mcp";
const prompt = "Look up how to roll back a slot swap";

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
});
