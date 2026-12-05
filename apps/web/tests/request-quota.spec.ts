import { expect, request, test, type APIRequestContext } from "@playwright/test";
import { browserPassword } from "./browser-auth";
import { selectModel } from "./model-picker";

async function signIn(baseURL: string, username: string) {
  const client = await request.newContext({
    baseURL, extraHTTPHeaders: { Origin: new URL(baseURL).origin },
    storageState: { cookies: [], origins: [] },
  });
  await expect(await client.post("/api/session", { data: { username, password: browserPassword } })).toBeOK();
  return client;
}

async function used(client: APIRequestContext): Promise<number> {
  const response = await client.get("/api/usage");
  await expect(response).toBeOK();
  const usage = await response.json() as { used: number; resets_at: string };
  expect(new Date(usage.resets_at).getUTCHours()).toBe(0);
  return usage.used;
}

const remote = { provider: "openrouter", model: "deterministic" };

test("counts retries, blocks Compare, and updates the daily meter after a reply", async ({ baseURL, browser }) => {
  const client = await signIn(baseURL!, "playwright-quota");
  try {
    expect(await used(client)).toBe(0);
    const failed = await client.post("/api/conversations/stream", {
      data: { ...remote, content: "Fail a provider run" },
    });
    await expect(failed).toBeOK();
    expect(await failed.text()).toContain("HTTP 502");
    expect(await used(client)).toBe(1);

    const history = await client.get("/api/conversations?q=Fail+a+provider+run");
    const [chat] = await history.json();
    const saved = await client.get(`/api/conversations/${chat.id}`);
    const { model_runs: [run] } = await saved.json();
    const retry = await client.post(`/api/model-runs/${run.id}/retry`, { data: {} });
    await expect(retry).toBeOK();
    expect(await retry.text()).toContain("HTTP 502");
    expect(await used(client)).toBe(2);

    const compare = await client.post("/api/comparisons/stream", {
      data: { content: "Both lanes need a slot", agents: [remote, remote] },
    });
    expect(compare.status()).toBe(429);
    expect(Number(compare.headers()["retry-after"])).toBeGreaterThan(0);
    expect(await used(client)).toBe(2);
    expect(await (await client.get("/api/comparisons")).json()).toEqual([]);

    const page = await browser.newPage({ baseURL, storageState: await client.storageState() });
    try {
      await page.goto("/");
      const meter = page.getByRole("region", { name: "Daily request usage" });
      await expect(meter.getByRole("status")).toHaveText("2 / 3");
      await expect(meter.locator("time")).toBeVisible();
      await selectModel(page, "Router chat");
      await page.getByRole("textbox", { name: "Message" }).fill("Use the last slot");
      await page.getByRole("button", { name: "Send", exact: true }).click();
      await expect(page.getByRole("log").getByText("Router reply: Use the last slot")).toBeVisible();
      await expect(meter.getByRole("status")).toHaveText("3 / 3");
    } finally {
      await page.close();
    }
    const blocked = await client.post("/api/conversations/stream", {
      data: { ...remote, content: "Too many requests" },
    });
    expect(blocked.status()).toBe(429);

    const local = await client.post("/api/conversations/stream", {
      data: { provider: "deterministic", model: "deterministic", content: "Use the local model" },
    });
    await expect(local).toBeOK();
    expect(await local.text()).toContain("You said: Use the local model");
    expect(await used(client)).toBe(3);
  } finally {
    await client.dispose();
  }
});

for (const { kind, username, prompt } of [
  { kind: "html_request", username: "playwright-tools-quota", prompt: "Create an interactive HTML artifact from the CSV" },
  { kind: "summary_request", username: "playwright-summary-quota", prompt: "Sum the amount in the CSV" },
]) {
  test(`stops ${kind} at the limit and saves the CSV result`, async ({ baseURL }) => {
    test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires local Docker and the CSV sandbox image.");
    const client = await signIn(baseURL!, username);
    try {
      const reply = await client.post("/api/conversations/stream", {
        data: {
          provider: "openrouter", model: "vendor/router-tools",
          content: prompt,
          csv_attachment: { filename: "sales.csv", content: "region,amount\nEast,17\nWest,25\n" },
        },
      });
      await expect(reply).toBeOK();
      const events = (await reply.text()).split("\n").filter((line) => line.startsWith("data: "))
        .map((line) => JSON.parse(line.slice(6)));
      expect(events.at(-1)).toMatchObject({
        type: "failed",
        run: { tool_error: expect.stringContaining("exceed your daily limit"), steps: [
          { kind: "model_request", status: "completed" },
          { kind: "python_execution", status: "completed" },
          { kind, status: "failed" },
        ] },
      });
      const saved = await client.get(`/api/model-runs/${events.at(-1).run_id}`);
      expect(await saved.json()).toMatchObject({ csv_analysis: { result_json: '{"total": 42}' } });
      expect(await used(client)).toBe(1);
    } finally {
      await client.dispose();
    }
  });
}
