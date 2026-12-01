import { expect, test } from "@playwright/test";

test("analyzes an attached CSV again after reopening the conversation", async ({ page }) => {
  test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires local Docker and the CSV sandbox image.");
  await page.goto("/");
  const file = { name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from("region,amount\nEast,11\nWest,23\n") };
  const message = page.getByRole("textbox", { name: "Message" });
  const send = page.getByRole("button", { name: "Send" });
  const answer = page.getByText("CSV data rows: 2.", { exact: true });

  await message.fill("Create an interactive sales dashboard");
  await send.click();
  await expect(page.getByText("Completed · deterministic", { exact: true })).toBeVisible();
  await page.getByLabel("Attach CSV").setInputFiles(file);
  await expect(page.getByText("CSV · sales.csv", { exact: true })).toBeVisible();
  await message.fill("Sort the CSV by the amount column.");
  await send.click();
  await expect(answer).toHaveCount(1, { timeout: 15_000 });
  await expect(page.getByText("CSV attached · sales.csv", { exact: true })).toBeVisible();
  await expect(message).toBeEnabled();

  await page.reload();
  await expect(page.getByText("CSV attached · sales.csv", { exact: true })).toBeVisible();
  await message.fill("Filter the CSV by region.");
  await send.click();
  await expect(answer).toHaveCount(2, { timeout: 15_000 });
  await expect(message).toBeEnabled();

  const id = new URL(page.url()).searchParams.get("conversation");
  const response = await page.request.get(`/api/conversations/${id}`);
  await expect(response).toBeOK();
  expect((await response.json()).csv_file).toEqual({ filename: file.name, size_bytes: file.buffer.length });

  const replacement = await page.request.post("/api/conversations/stream", {
    data: { conversation_id: id, content: "Replace the file.", csv_attachment: { filename: "other.csv", content: "name\nA\n" } },
  });
  expect(replacement.status()).toBe(409);
});
