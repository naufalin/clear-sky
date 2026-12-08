import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import type { Conversation } from "../src/conversation";
import { selectModel } from "./model-picker";

test.beforeEach(() => {
  test.skip(process.env.TEST_DOCX_SANDBOX !== "1", "Requires the local Word sandbox image.");
});

test("repairs a Word report from CSV data and downloads it after reopening Chat", async ({ page }) => {
  await page.goto("/");
  await selectModel(page, "Router tools");
  await page.getByLabel("Attach CSV").setInputFiles({
    name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from("region,orders\nEast,11\nWest,23\nEast,8\n"),
  });
  await page.getByRole("textbox", { name: "Message" }).fill("Write a sales report in Word with a table and chart");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const card = page.getByRole("region", { name: "sales-report.docx version 1", exact: true });
  await expect(card.getByText("Download Word · Version 1")).toBeVisible();
  await expect(card.getByRole("button", { name: "Revise sales-report.docx" })).toHaveCount(0);
  const id = new URL(page.url()).searchParams.get("conversation");
  await page.reload();
  const link = card.getByRole("link", { name: "Download sales-report.docx" });
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect(download.suggestedFilename()).toBe("sales-report.docx");
  const file = readFileSync(await download.path());
  expect(file.includes(Buffer.from("word/document.xml"))).toBe(true);
  expect(file.includes(Buffer.from("word/media/image1.png"))).toBe(true);
  const response = await page.request.get((await link.getAttribute("href"))!);
  expect(response.headers()["content-type"]).toBe("application/vnd.openxmlformats-officedocument.wordprocessingml.document");
  expect(await response.body()).toEqual(file);
  const saved = await (await page.request.get(`/api/conversations/${id}`)).json() as Conversation;
  expect(saved.model_runs[0].steps?.map(({ kind, status }) => [kind, status])).toEqual([
    ["model_request", "completed"], ["docx_generation", "failed"],
    ["model_request", "completed"], ["docx_generation", "completed"],
  ]);
  await page.getByRole("textbox", { name: "Message" }).fill("Add a heading to that document");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText("Word documents support generation only.");
  await expect(card).toBeVisible();
});

test("saves a separate Word document in each Compare lane", async ({ page }) => {
  await page.goto("/compare");
  await page.getByRole("textbox", { name: "Message both agents" }).fill("Generate a sample Word report");
  await page.getByRole("button", { name: "Send to both" }).click();
  const links = ["Agent A", "Agent B"].map((name) => page.getByRole("region", { name, exact: true })
    .getByRole("link", { name: "Download sample.docx", exact: true }));
  for (const link of links) await expect(link).toBeVisible();
  await page.reload();
  const paths = await Promise.all(links.map((link) => link.getAttribute("href")));
  expect(new Set(paths).size).toBe(2);
  for (const path of paths) await expect(await page.request.get(path!)).toBeOK();
});
