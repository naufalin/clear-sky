import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import type { Conversation } from "../src/conversation";
import { selectModel } from "./model-picker";

test.beforeEach(() => {
  test.skip(process.env.TEST_XLSX_SANDBOX !== "1", "Requires the local Excel sandbox image.");
});

test("repairs a workbook from attached data and downloads it after reopening Chat", async ({ page }) => {
  await page.goto("/");
  await selectModel(page, "Router tools");
  await page.getByLabel("Attach CSV").setInputFiles({
    name: "sales.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("region,amount\nEast,11\nWest,23\nEast,8\n"),
  });
  await page.getByRole("textbox", { name: "Message" }).fill("Build an Excel workbook from the attached CSV with a summary and chart");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const workbook = page.getByRole("link", { name: "Download sales.xlsx", exact: true });
  await expect(workbook).toBeVisible();
  await expect(page.getByRole("region", { name: "Artifact workspace" })).toHaveCount(0);
  const id = new URL(page.url()).searchParams.get("conversation");
  await page.reload();
  const [download] = await Promise.all([page.waitForEvent("download"), workbook.click()]);
  expect(download.suggestedFilename()).toBe("sales.xlsx");
  expect(readFileSync(await download.path()).subarray(0, 4)).toEqual(Buffer.from([0x50, 0x4b, 3, 4]));

  const response = await page.request.get((await workbook.getAttribute("href"))!);
  await expect(response).toBeOK();
  expect(response.headers()["content-type"]).toBe("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
  const saved = await (await page.request.get(`/api/conversations/${id}`)).json() as Conversation;
  expect(saved.model_runs[0].steps?.map(({ kind, status }) => [kind, status])).toEqual([
    ["model_request", "completed"], ["xlsx_generation", "failed"],
    ["model_request", "completed"], ["xlsx_generation", "completed"],
  ]);
});

test("saves a separate downloadable workbook in each Compare lane", async ({ page }) => {
  await page.goto("/compare");
  await page.getByRole("textbox", { name: "Message both agents" }).fill("Generate a sample Excel workbook");
  await page.getByRole("button", { name: "Send to both" }).click();
  const links = ["Agent A", "Agent B"].map((name) => page.getByRole("region", { name, exact: true })
    .getByRole("link", { name: "Download sample.xlsx", exact: true }));
  for (const link of links) await expect(link).toBeVisible();
  await page.reload();
  const paths = await Promise.all(links.map((link) => link.getAttribute("href")));
  expect(new Set(paths).size).toBe(2);
  for (const path of paths) await expect(await page.request.get(path!)).toBeOK();
});
