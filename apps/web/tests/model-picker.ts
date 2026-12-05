import type { Locator, Page } from "@playwright/test";

export function modelPicker(scope: Page | Locator) {
  return scope.getByRole("button", { name: "Model", exact: true });
}

export async function selectModel(page: Page, model: string, scope: Page | Locator = page) {
  await modelPicker(scope).click();
  await page.getByRole("dialog", { name: "Select model" }).getByRole("button", { name: model, exact: true }).click();
}
