import { expect, test } from "@playwright/test";

test("shows artifact progress and retries the same saved turn with a new effort", async ({ page }) => {
  await page.goto("/");
  const model = page.getByRole("combobox", { name: "Model", exact: true });
  const effort = page.getByRole("combobox", { name: "Reasoning effort" });
  await expect(effort).toBeHidden();
  await model.selectOption("test-agent-controls");
  await effort.selectOption("high");
  await page.getByText("System prompt", { exact: true }).click();
  await page.getByRole("textbox", { name: "System prompt" }).fill("Use direct labels.");
  const message = page.getByRole("textbox", { name: "Message", exact: true });
  await message.fill("Create an interactive sales dashboard");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText("Creating HTML artifact…", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Artifact workspace" })).toBeHidden();
  await expect(page.getByRole("alert")).toContainText("The artifact reached the output limit.");

  const id = new URL(page.url()).searchParams.get("conversation");
  const failed = await (await page.request.get(`/api/conversations/${id}`)).json();
  expect(failed.messages).toHaveLength(1);
  expect(failed.model_runs[0].settings.reasoning_effort).toBe("high");
  await page.reload();
  await expect(effort).toHaveValue("high");
  await effort.selectOption("low");
  await message.fill("Keep this draft");
  await page.getByRole("button", { name: "Retry failed turn" }).click();
  await expect(page.getByText("Creating HTML artifact…", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Sales dashboard version 1" }))
    .toContainText("HTML saved · Version 1");
  await expect(message).toHaveValue("Keep this draft");
  const completed = page.getByText("Completed · test-agent-controls", { exact: true });
  await completed.click();
  const details = page.locator("details").filter({ has: completed });
  await expect(details.getByText("Run reasoning effort", { exact: true })).toBeVisible();
  await expect(details.getByText("Use direct labels.", { exact: true })).toBeVisible();

  const saved = await (await page.request.get(`/api/conversations/${id}`)).json();
  expect(saved.messages).toHaveLength(2);
  expect(saved.model_runs).toHaveLength(2);
  expect(saved.model_runs[1]).toMatchObject({
    user_message_id: failed.messages[0].id, status: "completed", settings: { reasoning_effort: "low" },
  });
  const record = await (await page.request.get(`/api/model-runs/${saved.model_runs[1].id}`)).json();
  expect(record.input_messages).toEqual([{ role: "user", content: failed.messages[0].content }]);
  const stale = await page.request.post(`/api/model-runs/${saved.model_runs[0].id}/retry`, { data: {} });
  expect(stale.status()).toBe(409);
  const unsupported = await page.request.post("/api/conversations/stream", {
    data: { content: "Try unsupported effort", model: "deterministic", reasoning_effort: "high" },
  });
  expect(unsupported.status()).toBe(422);
});

test("retries an explicit artifact edit with the original target", async ({ page }) => {
  await page.goto("/");
  const message = page.getByRole("textbox", { name: "Message", exact: true });
  const send = page.getByRole("button", { name: "Send", exact: true });
  for (const prompt of ["Create an interactive sales dashboard", "Create an interactive calculator"]) {
    await message.fill(prompt);
    await send.click();
    await expect(message).toBeEnabled();
  }
  await page.getByRole("combobox", { name: "Model", exact: true }).selectOption("test-revision-failure");
  await page.getByRole("button", { name: "Revise Sales dashboard", exact: true }).click();
  await message.fill("Add a date filter");
  await send.click();
  await expect(page.getByText("Could not revise the HTML artifact.", { exact: true })).toBeVisible();
  await page.getByRole("combobox", { name: "Model", exact: true }).selectOption("deterministic");
  await page.getByRole("button", { name: "Retry failed turn" }).click();
  await expect(page.getByRole("region", { name: "Sales dashboard version 2" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Calculator version 2" })).toHaveCount(0);
  const id = new URL(page.url()).searchParams.get("conversation");
  const saved = await (await page.request.get(`/api/conversations/${id}`)).json();
  expect(saved.messages.filter((item: { role: string }) => item.role === "user")).toHaveLength(3);
  expect(saved.model_runs[3].settings.revision_source_version_id)
    .toBe(saved.model_runs[2].settings.revision_source_version_id);
});
