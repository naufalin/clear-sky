import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import type { Conversation } from "../src/conversation";
import { selectModel } from "./model-picker";

test.beforeEach(() => {
  test.skip(process.env.TEST_PPTX_SANDBOX !== "1", "Requires the local PowerPoint sandbox image.");
});

test("checks a PowerPoint presentation again after correction and keeps the download after reload", async ({ page }) => {
  await page.goto("/");
  await selectModel(page, "Router tools");
  await page.getByLabel("Attach CSV").setInputFiles({
    name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from("region,orders\nEast,11\nWest,23\nEast,8\n"),
  });
  await page.getByRole("textbox", { name: "Message" }).fill("Create a PowerPoint presentation with a sales chart");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const card = page.getByRole("region", { name: "sales-report.pptx version 1", exact: true });
  await expect(card.getByText("Download PowerPoint · Version 1")).toBeVisible();
  const id = new URL(page.url()).searchParams.get("conversation");
  await page.reload();
  const link = card.getByRole("link", { name: "Download sales-report.pptx" });
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect(download.suggestedFilename()).toBe("sales-report.pptx");
  const file = readFileSync(await download.path());
  expect(file.includes("ppt/slides/slide1.xml")).toBe(true);
  expect(file.includes("ppt/charts/chart1.xml")).toBe(true);
  const response = await page.request.get((await link.getAttribute("href"))!);
  await expect(response).toBeOK();
  expect(response.headers()["content-type"]).toBe("application/vnd.openxmlformats-officedocument.presentationml.presentation");
  expect(await response.body()).toEqual(file);
  const saved = await (await page.request.get(`/api/conversations/${id}`)).json() as Conversation;
  expect(saved.model_runs[0].steps?.map(({ kind, status }) => [kind, status])).toEqual([
    ["model_request", "completed"], ["pptx_generation", "failed"],
    ["model_request", "completed"], ["pptx_generation", "completed"],
  ]);
});

test("saves a separate PowerPoint presentation in each Compare lane", async ({ page }) => {
  await page.goto("/compare");
  await page.getByRole("textbox", { name: "Message both agents" }).fill("Generate a sample PowerPoint presentation");
  await page.getByRole("button", { name: "Send to both" }).click();
  const links = ["Agent A", "Agent B"].map((name) => page.getByRole("region", { name, exact: true })
    .getByRole("link", { name: "Download sample.pptx", exact: true }));
  for (const link of links) await expect(link).toBeVisible();
  await page.reload();
  const paths = await Promise.all(links.map((link) => link.getAttribute("href")));
  expect(new Set(paths).size).toBe(2);
  for (const path of paths) await expect(await page.request.get(path!)).toBeOK();
});
