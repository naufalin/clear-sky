import { expect, test } from "@playwright/test";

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
  await send.click();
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
