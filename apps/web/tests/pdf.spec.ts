import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import type { Conversation } from "../src/conversation";
import { selectModel } from "./model-picker";

test.beforeEach(() => {
  test.skip(process.env.TEST_PDF_SANDBOX !== "1", "Requires the local PDF sandbox image.");
});

test("renders a PDF from attached data after one correction and downloads it after reload", async ({ page }) => {
  await page.goto("/");
  await selectModel(page, "Router tools");
  await page.getByLabel("Attach CSV").setInputFiles({
    name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from("region,orders\nEast,11\nWest,23\nEast,8\n"),
  });
  await page.getByRole("textbox", { name: "Message" }).fill("Create a PDF sales report with page numbers and a chart");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const card = page.getByRole("region", { name: "sales-report.pdf version 1", exact: true });
  await expect(card.getByText("Download PDF · Version 1")).toBeVisible();
  const id = new URL(page.url()).searchParams.get("conversation");
  await page.reload();
  const link = card.getByRole("link", { name: "Download sales-report.pdf" });
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect(download.suggestedFilename()).toBe("sales-report.pdf");
  const file = readFileSync(await download.path());
  expect(file.subarray(0, 5).toString()).toBe("%PDF-");
  const response = await page.request.get((await link.getAttribute("href"))!);
  await expect(response).toBeOK();
  expect(response.headers()["content-type"]).toBe("application/pdf");
  expect(await response.body()).toEqual(file);
  const saved = await (await page.request.get(`/api/conversations/${id}`)).json() as Conversation;
  expect(saved.model_runs[0].steps?.map(({ kind, status }) => [kind, status])).toEqual([
    ["model_request", "completed"], ["pdf_generation", "failed"],
    ["model_request", "completed"], ["pdf_generation", "completed"],
  ]);
});

test("saves a separate PDF report in each Compare lane", async ({ page }) => {
  await page.goto("/compare");
  await page.getByRole("textbox", { name: "Message both agents" }).fill("Generate a sample PDF report");
  await page.getByRole("button", { name: "Send to both" }).click();
  const links = ["Agent A", "Agent B"].map((name) => page.getByRole("region", { name, exact: true })
    .getByRole("link", { name: "Download sample.pdf", exact: true }));
  for (const link of links) await expect(link).toBeVisible();
  await page.reload();
  const paths = await Promise.all(links.map((link) => link.getAttribute("href")));
  expect(new Set(paths).size).toBe(2);
  for (const path of paths) await expect(await page.request.get(path!)).toBeOK();
});
