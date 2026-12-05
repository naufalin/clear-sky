import { expect, test } from "@playwright/test";
import type { Conversation } from "../src/conversation";
import { browserPassword } from "./browser-auth";

test("requires sign-in and keeps every saved resource private to its owner", async ({ page, browser }) => {
  await page.goto("/");
  await page.getByRole("textbox", { name: "Message", exact: true }).fill("Create an interactive sales dashboard");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByRole("button", { name: "Open Sales dashboard preview" })).toBeVisible();

  const chatURL = new URL(page.url());
  const conversationPath = `/api/conversations/${chatURL.searchParams.get("conversation")}`;
  const chatResponse = await page.request.get(conversationPath);
  const conversation = await chatResponse.json() as Conversation;
  const [version] = conversation.messages.flatMap((message) => message.artifacts);
  const runPath = `/api/model-runs/${conversation.model_runs[0].id}`;
  const artifactPath = `${conversationPath}/artifact-versions/${version.id}`;
  await expect(await page.request.get(`${artifactPath}/source`)).toBeOK();
  const csv = await page.request.post("/api/conversations/stream", {
    headers: { Origin: chatURL.origin },
    data: {
      conversation_id: conversation.id, content: "Count this CSV",
      csv_attachment: { filename: "private.csv", content: "amount\n42\n" },
    },
  });
  await expect(csv).toBeOK();
  await csv.text();
  const withCsv = await page.request.get(conversationPath);
  expect((await withCsv.json() as Conversation).csv_file?.filename).toBe("private.csv");

  await page.getByRole("link", { name: "Compare agents" }).click();
  await page.getByRole("textbox", { name: "Message both agents" }).fill("Compare private replies");
  await page.getByRole("button", { name: "Send to both" }).click();
  await expect(page.getByText("Completed · deterministic", { exact: true })).toBeVisible();
  const compareURL = new URL(page.url());
  const comparisonPath = `/api/comparisons/${compareURL.searchParams.get("comparison")}`;
  const compareResponse = await page.request.get(comparisonPath);
  const comparison = await compareResponse.json();

  const context = await browser.newContext({ baseURL: chatURL.origin, storageState: { cookies: [], origins: [] } });
  try {
    const guest = await context.newPage();
    for (const path of ["/api/models", conversationPath, comparisonPath, `${artifactPath}/preview`]) {
      expect((await guest.request.get(path)).status()).toBe(401);
    }
    await guest.goto(chatURL.href);
    await expect(guest).toHaveURL(/\/login\?next=/);
    await guest.getByLabel("Username").fill("playwright-guest");
    await guest.getByLabel("Password").fill("incorrect-password");
    await guest.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(guest.getByRole("alert")).toHaveText("Incorrect username or password.");
    await guest.getByLabel("Password").fill(browserPassword);
    await guest.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(guest).toHaveURL(chatURL.href);
    await expect(guest.getByRole("alert")).toContainText("Conversation not found.");

    const cookie = (await context.cookies()).find((item) => item.name === "clear_sky_session");
    expect(cookie?.httpOnly).toBe(true);
    expect(cookie?.sameSite).toBe("Lax");
    for (const path of [
      conversationPath, comparisonPath, runPath, `${artifactPath}/source`, `${artifactPath}/preview`,
      ...comparison.lanes.map((lane: Conversation) => `/api/conversations/${lane.id}`),
    ]) {
      const response = await guest.request.get(path);
      expect(response.status()).toBe(404);
      expect(response.headers()["cache-control"]).toBe("no-store");
    }
    const headers = { Origin: chatURL.origin };
    const foreignMutations = [
      guest.request.patch(conversationPath, { headers, data: { title: "Changed by guest" } }),
      guest.request.post("/api/conversations/stream", {
        headers, data: { conversation_id: conversation.id, content: "Foreign request" },
      }),
      guest.request.post("/api/comparisons/stream", {
        headers,
        data: {
          comparison_id: compareURL.searchParams.get("comparison"), content: "Foreign request",
          agents: [{ model: "deterministic" }, { model: "deterministic-alt" }],
        },
      }),
      guest.request.post(`${runPath}/retry`, { headers, data: {} }),
      guest.request.post(`${runPath}/cancel`, { headers }),
    ];
    for (const response of await Promise.all(foreignMutations)) expect(response.status()).toBe(404);
    expect((await guest.request.get("/api/conversations")).ok()).toBe(true);
    const comparisons = await guest.request.get("/api/comparisons");
    expect(await comparisons.json()).toEqual([]);

    await guest.getByRole("button", { name: "Sign out" }).click();
    await expect(guest).toHaveURL(/\/login$/);
    const replay = await guest.request.get("/api/session", { headers: { Cookie: `${cookie!.name}=${cookie!.value}` } });
    expect(replay.status()).toBe(401);
    await expect(await page.request.get(comparisonPath)).toBeOK();
  } finally {
    await context.close();
  }
});

test("rejects cross-origin mutations and rate-limits repeated invalid credentials", async ({ page }) => {
  await page.goto("/");
  const origin = new URL(page.url()).origin;
  for (const value of ["https://other.example", "null", null]) {
    const headers = value ? { Origin: value } : undefined;
    const rejected = await page.request.post("/api/conversations/stream", { headers, data: { content: "Rejected" } });
    expect(rejected.status()).toBe(403);
    const logout = await page.request.delete("/api/session", { headers });
    expect(logout.status()).toBe(403);
  }
  const username = `missing-${Date.now()}`;
  for (let attempt = 0; attempt < 11; attempt += 1) {
    const response = await page.request.post("/api/session", {
      headers: { Origin: origin }, data: { username, password: browserPassword },
    });
    expect(response.status()).toBe(attempt < 10 ? 401 : 429);
    if (attempt === 10) expect(Number(response.headers()["retry-after"])).toBeGreaterThan(0);
  }
});
