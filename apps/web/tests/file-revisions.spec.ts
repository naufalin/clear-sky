import { expect, test, type Page } from "@playwright/test";
import type { Comparison } from "../src/comparison";
import type { Conversation } from "../src/conversation";
import { selectModel } from "./model-picker";

async function send(page: Page, prompt: string, compare = false) {
  await page.getByRole("textbox", { name: compare ? "Message both agents" : "Message", exact: true }).fill(prompt);
  await page.getByRole("button", { name: compare ? "Send to both" : "Send", exact: true }).click();
}

test("asks which CSV to edit and keeps the old download when the selected file changes", async ({ page }) => {
  test.skip(process.env.TEST_CSV_SANDBOX !== "1", "Requires the local CSV sandbox image.");
  await page.goto("/");
  const csv = page.getByRole("region", { name: "sample.csv version 1", exact: true });
  await send(page, "Generate a sample CSV");
  await expect(csv).toHaveCount(1);
  await send(page, "Generate a sample CSV");
  await expect(csv).toHaveCount(2);
  const originals = await Promise.all([0, 1].map((i) => csv.nth(i).getByRole("link").getAttribute("href")));

  await send(page, "Reverse the rows in the CSV");
  await expect(page.getByText("Which artifact should I revise? Name it or select Revise on its card.", { exact: true })).toBeVisible();
  await expect(csv).toHaveCount(2);
  await csv.nth(1).getByRole("button", { name: "Revise sample.csv" }).click();
  await expect(page.getByRole("textbox", { name: "Message", exact: true })).toBeFocused();
  await send(page, "Reverse the rows");
  const revised = page.getByRole("region", { name: "sample.csv version 2", exact: true });
  await expect(revised).toBeVisible();
  await page.reload();
  await expect(csv.nth(1).getByRole("button", { name: "Revise sample.csv" })).toHaveCount(0);
  await expect(revised.getByRole("button", { name: "Revise sample.csv" })).toBeVisible();
  for (const path of originals) {
    const file = await page.request.get(path!);
    await expect(file).toBeOK();
    expect(await file.text()).toBe("product,units\r\nNotebook,12\r\nPencil,18\r\n");
  }
  const file = await page.request.get((await revised.getByRole("link").getAttribute("href"))!);
  expect(await file.text()).toBe("product,units\r\nPencil,18\r\nNotebook,12\r\n");
  const id = new URL(page.url()).searchParams.get("conversation");
  const saved = await (await page.request.get(`/api/conversations/${id}`)).json() as Conversation;
  const versions = saved.messages.flatMap(({ artifacts }) => artifacts);
  expect(versions[2].artifact_id).toBe(versions[1].artifact_id);
  expect(versions[2].artifact_id).not.toBe(versions[0].artifact_id);
  expect(saved.model_runs.at(-1)?.settings?.revision_source_version_id).toBe(versions[1].id);
});

test("revises a workbook by name and retries a failed edit from the saved version", async ({ page }) => {
  test.skip(process.env.TEST_XLSX_SANDBOX !== "1", "Requires the local Excel sandbox image.");
  await page.goto("/");
  await selectModel(page, "Router tools");
  await page.getByLabel("Attach CSV").setInputFiles({
    name: "input.csv", mimeType: "text/csv", buffer: Buffer.from("region,amount\nEast,11\nWest,23\n"),
  });
  await send(page, "Build an Excel workbook from the attached CSV");
  const original = page.getByRole("region", { name: "sales.xlsx version 1", exact: true });
  await expect(original).toBeVisible();
  const originalPath = (await original.getByRole("link").getAttribute("href"))!;
  const originalData = await (await page.request.get(originalPath)).body();
  await send(page, "Add a chart to sales.xlsx");
  const revised = page.getByRole("region", { name: "sales.xlsx version 2", exact: true });
  await expect(revised).toBeVisible();
  expect(await (await page.request.get(originalPath)).body()).toEqual(originalData);
  const revisedPath = (await revised.getByRole("link").getAttribute("href"))!;
  const revisedData = await (await page.request.get(revisedPath)).body();
  expect(revisedData.includes(Buffer.from("xl/charts/chart2.xml"))).toBe(true);

  await send(page, "Add another chart to sales.xlsx and check the retry");
  const retry = page.getByRole("button", { name: "Retry failed turn" });
  await expect(retry).toBeVisible();
  const third = page.getByRole("region", { name: "sales.xlsx version 3", exact: true });
  await expect(third).toHaveCount(0);
  expect(await (await page.request.get(revisedPath)).body()).toEqual(revisedData);
  await selectModel(page, "Router tools alternate");
  await retry.click();
  await expect(third).toBeVisible();
  const thirdData = await (await page.request.get((await third.getByRole("link").getAttribute("href"))!)).body();
  expect(thirdData.includes(Buffer.from("xl/charts/chart3.xml"))).toBe(true);
});

test("targets the saved file in each Compare lane and rejects a target from the other lane", async ({ page }) => {
  test.skip(process.env.TEST_XLSX_SANDBOX !== "1", "Requires the local Excel sandbox image.");
  await page.goto("/compare");
  await send(page, "Generate a sample Excel workbook", true);
  const left = page.getByRole("region", { name: "Agent A", exact: true });
  const right = page.getByRole("region", { name: "Agent B", exact: true });
  const target = { name: "Revise sample.xlsx", exact: true };
  await expect(left.getByRole("button", target)).toBeVisible();
  await expect(right.getByRole("button", target)).toBeVisible();
  const url = new URL(page.url());
  const id = url.searchParams.get("comparison");
  const getComparison = async () => await (await page.request.get(`/api/comparisons/${id}`)).json() as Comparison;
  const original = await getComparison();
  const targetA = original.lanes[0].messages.flatMap(({ artifacts }) => artifacts)[0];
  const response = await page.request.post("/api/comparisons/stream", {
    headers: { Origin: url.origin },
    data: {
      comparison_id: id, content: "Add a chart", agents: [
        { model: "deterministic" }, { model: "deterministic-alt", revision_artifact_id: targetA.artifact_id },
      ],
    },
  });
  expect(response.status()).toBe(404);
  expect((await getComparison()).lanes).toEqual(original.lanes);

  await left.getByRole("button", target).click();
  await right.getByRole("button", target).click();
  await expect(page.getByText("Agent A · Revising sample.xlsx")).toBeVisible();
  await expect(page.getByText("Agent B · Revising sample.xlsx")).toBeVisible();
  await send(page, "Add a chart", true);
  for (const lane of [left, right]) {
    await expect(lane.getByRole("region", { name: "sample.xlsx version 2", exact: true })).toBeVisible();
  }
  const revised = await getComparison();
  for (const [index, lane] of revised.lanes.entries()) {
    const [first, next] = lane.messages.flatMap(({ artifacts }) => artifacts);
    expect(first).toEqual(original.lanes[index].messages.flatMap(({ artifacts }) => artifacts)[0]);
    expect(next.artifact_id).toBe(first.artifact_id);
    expect(lane.model_runs.at(-1)?.settings?.revision_source_version_id).toBe(first.id);
  }
});
