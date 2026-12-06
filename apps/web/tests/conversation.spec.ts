import { expect, test } from "@playwright/test";
import { modelPicker, selectModel } from "./model-picker";

test("shows reply text before the model run ends", async ({ page }) => {
  await page.goto("/");
  const conversation = page.getByRole("log", { name: "Conversation" });
  const partialReply = await conversation.evaluateHandle((element) => {
    const observed = { partial: false };
    const observer = new MutationObserver(() => {
      const text = element.textContent ?? "";
      if (text.includes("You said:") && !text.includes("You said: Hello, Clear Sky")) {
        observed.partial = true;
        observer.disconnect();
      }
    });
    observer.observe(element, { childList: true, subtree: true, characterData: true });
    return observed;
  });

  await page.getByRole("textbox", { name: "Message" }).fill("Hello, Clear Sky");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(conversation.getByText("You said: Hello, Clear Sky", { exact: true })).toBeVisible();
  expect((await partialReply.jsonValue()).partial).toBe(true);
  await expect(page.getByRole("textbox", { name: "Message" })).toBeEnabled();
});

test("reopens a saved conversation and uses its messages in a follow-up", async ({ page }) => {
  await page.goto("/");
  const conversation = page.getByRole("log", { name: "Conversation" });
  const message = page.getByRole("textbox", { name: "Message" });
  const send = page.getByRole("button", { name: "Send" });

  const firstMessage = "My note says Awan ☁";
  await message.fill(firstMessage);
  await message.press("Enter");
  await expect(message).toHaveValue(firstMessage + "\n");
  await message.press("Meta+Enter");
  await expect(conversation.getByText(`You said: ${firstMessage}`, { exact: true })).toBeVisible();
  await expect(page).toHaveURL(/\?conversation=[0-9a-f-]+$/);
  await expect(message).toBeEnabled();

  await page.reload();
  await expect(conversation.getByText(firstMessage, { exact: true })).toBeVisible();
  await expect(conversation.getByText(`You said: ${firstMessage}`, { exact: true })).toBeVisible();

  const followUp = "What did I tell you?";
  await message.fill(followUp);
  await send.click();
  await expect(
    conversation.getByText(
      `Earlier messages: 2. Earlier you said: ${firstMessage} You said: ${followUp}`,
      { exact: true },
    ),
  ).toBeVisible();
  await expect(message).toBeEnabled();

  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  await expect(response).toBeOK();
  const saved = await response.json();
  expect(saved.messages).toHaveLength(4);
  expect(saved.model_runs).toMatchObject([0, 2].map((index) => ({
    status: "completed",
    user_message_id: saved.messages[index].id,
    assistant_message_id: saved.messages[index + 1].id,
  })));
});

test("saves the selected model, system prompt, and run details", async ({ page }) => {
  await page.goto("/");
  await selectModel(page, "deterministic-alt");
  await page.getByText("System prompt", { exact: true }).click();
  await page.getByRole("textbox", { name: "System prompt" }).fill("Give a short answer.");

  const message = page.getByRole("textbox", { name: "Message" });
  await message.fill("Check saved settings");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("You said: Check saved settings", { exact: true })).toBeVisible();
  await expect(message).toBeEnabled();
  await page.reload();

  await expect(modelPicker(page)).toHaveText("deterministic-alt");
  await page.getByText("System prompt", { exact: true }).click();
  await expect(page.getByRole("textbox", { name: "System prompt" })).toHaveValue("Give a short answer.");
  await page.getByText("Completed · deterministic-alt", { exact: true }).click();
  await expect(page.getByText("Time to first text", { exact: true })).toBeVisible();
  await expect(page.getByText("Unavailable", { exact: true }).first()).toBeVisible();

  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  await expect(response).toBeOK();
  const saved = await response.json();
  expect(saved.model_runs).toHaveLength(1);
  const details = await page.request.get(`/api/model-runs/${saved.model_runs[0].id}`);
  await expect(details).toBeOK();
  expect(await details.json()).toMatchObject({
    model: "deterministic-alt",
    system_prompt: "Give a short answer.",
    input_messages: [{ role: "user", content: "Check saved settings" }],
    settings: {},
    status: "completed",
    first_text_ms: expect.any(Number),
    total_latency_ms: expect.any(Number),
    usage: null,
    cost: null,
  });
});

test("stops a provider stream and keeps the previous reply", async ({ page }) => {
  await page.goto("/");
  const message = page.getByRole("textbox", { name: "Message" });
  const send = page.getByRole("button", { name: "Send" });

  await message.fill("Keep this reply");
  await send.click();
  await expect(page.getByText("You said: Keep this reply", { exact: true })).toBeVisible();
  await expect(message).toBeEnabled();

  await selectModel(page, "test-stall");
  await message.fill("Stop the next reply");
  await send.click();
  await expect(page.getByText("Waiting for Stop", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(page.getByText("Cancelled · test-stall", { exact: true })).toBeVisible();
  await expect(page.getByText("You said: Keep this reply", { exact: true })).toBeVisible();
  await expect(page.getByText("Waiting for Stop", { exact: true })).toHaveCount(0);

  await page.reload();
  await expect(page.getByText("Cancelled · test-stall", { exact: true })).toBeVisible();
  await selectModel(page, "test-closure");
  await message.fill("Check provider cleanup");
  await send.click();
  await expect(page.getByText("Provider stream closed.", { exact: true })).toBeVisible();
});

test("shows a live model step before text and restores the cancelled activity", async ({ page }) => {
  await page.goto("/");
  await selectModel(page, "test-stall");
  await page.getByRole("textbox", { name: "Message" }).fill("Check activity before text");
  await page.getByRole("button", { name: "Send" }).click();

  const activity = page.getByRole("region", { name: "Run activity" });
  const toggle = activity.getByRole("button", { name: /Activity/ });
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect(activity.getByRole("listitem")).toContainText("Waiting for model…");
  await expect(activity.getByRole("listitem")).toContainText("Running");

  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(toggle).toContainText("Cancelled");
  await page.reload();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await toggle.click();
  await expect(activity.getByRole("listitem")).toContainText("Model request");
  await expect(activity.getByRole("listitem")).toContainText("Cancelled");
});

test("shows a reasoning summary before reply text and keeps it after Stop", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await selectModel(page, "test-reasoning-summary");
  await page.getByRole("textbox", { name: "Message" }).fill("Stop after reasoning summary");
  await page.getByRole("button", { name: "Send" }).click();

  const activity = page.getByRole("region", { name: "Run activity" });
  await expect(activity.getByText("Reasoning summary", { exact: true })).toBeVisible();
  await expect(activity.getByText("Compare both cases before answering.")).toBeVisible();
  await expect(page.getByText("The cases give the same result.")).toHaveCount(0);

  await page.getByRole("button", { name: "Stop", exact: true }).click();
  const cancelled = activity.getByRole("button", { name: /Activity Cancelled/ });
  await expect(cancelled).toBeVisible();
  await page.reload();
  await cancelled.click();
  await expect(activity.getByText("Compare both cases before answering.")).toBeVisible();
  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  const saved = await response.json();
  expect(saved.messages).toHaveLength(1);
  expect(saved.model_runs[0]).toMatchObject({
    first_text_ms: null, steps: [{ status: "cancelled", reasoning_summary: "Compare both cases before answering." }],
  });
});

test("keeps failed and interrupted runs visible after reload", async ({ page }) => {
  await page.goto("/");
  const message = page.getByRole("textbox", { name: "Message" });
  const send = page.getByRole("button", { name: "Send" });

  await selectModel(page, "test-failure");
  await message.fill("Test provider failure");
  await send.click();
  await expect(page.getByText("Failed · test-failure", { exact: true })).toBeVisible();

  await selectModel(page, "test-interruption");
  await message.fill("Test provider stream ending early");
  await send.click();
  await expect(page.getByText("Interrupted · test-interruption", { exact: true })).toBeVisible();
  await expect(message).toBeEnabled();

  await page.reload();
  await expect(page.getByText("Failed · test-failure", { exact: true })).toBeVisible();
  await expect(page.getByText("Interrupted · test-interruption", { exact: true })).toBeVisible();
  await expect(page.getByText("Partial reply", { exact: true })).toHaveCount(0);
});

test("displays reported tokens and estimated cost with its source", async ({ page }) => {
  await page.goto("/");
  await selectModel(page, "test-priced");
  await page.getByRole("textbox", { name: "Message" }).fill("Check usage");
  await page.getByRole("button", { name: "Send" }).click();
  await page.getByText("Completed · test-priced", { exact: true }).click();

  await expect(page.getByText("test-priced-snapshot", { exact: true })).toBeVisible();
  await expect(page.getByText("12", { exact: true })).toBeVisible();
  const step = page.getByRole("list", { name: "Run steps" }).getByRole("listitem");
  await expect(step.getByText("10", { exact: true })).toBeVisible();
  await expect(step.getByText("2", { exact: true })).toBeVisible();
  await expect(step.getByText("$0.000015825 (estimated)", { exact: false })).toBeVisible();
  await expect(step.getByRole("link", { name: "Rate source" })).toHaveAttribute(
    "href", "https://developers.openai.com/api/docs/pricing",
  );
  await expect(step.getByText("2026-12-01", { exact: false })).toBeVisible();
});

test("refreshes a reopened run after the original tab disconnects", async ({ page, context }) => {
  await page.goto("/");
  await selectModel(page, "test-stall");
  await page.getByRole("textbox", { name: "Message" }).fill("Close the browser connection");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("Waiting for Stop", { exact: true })).toBeVisible();
  const url = new URL(page.url());
  const reopened = await context.newPage();
  await reopened.goto(url.href);
  await expect(reopened.getByText("Running · test-stall", { exact: true })).toBeVisible();
  await page.close();

  await expect(reopened.getByText("Interrupted · test-stall", { exact: true })).toBeVisible();
  await selectModel(reopened, "test-closure");
  await reopened.getByRole("textbox", { name: "Message" }).fill("Check disconnect cleanup");
  await reopened.getByRole("button", { name: "Send" }).click();
  await expect(reopened.getByText("Provider stream closed.", { exact: true })).toBeVisible();
});
