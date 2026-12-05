import { expect, test } from "@playwright/test";
import type { ModelCatalog } from "../src/conversation";
import { modelPicker } from "./model-picker";

const catalog: ModelCatalog = {
  provider_id: "openai",
  provider: "OpenAI",
  models: ["gpt-6-luna", "gpt-5.4-mini"],
  reasoning: {},
  groups: [
    {
      provider_id: "openai",
      provider: "OpenAI",
      selectable: true,
      tools_enabled: true,
      status: "ready",
      models: ["gpt-6-luna", "gpt-5.4-mini"].map((id) => ({
        id, name: id, supports_tools: true, supports_reasoning: true, supports_responses: true,
      })),
    },
    {
      provider_id: "openrouter",
      provider: "OpenRouter",
      selectable: true,
      tools_enabled: false,
      status: "ready",
      models: [
        { id: "vendor/example", name: "Example Agent", supports_tools: true, supports_reasoning: true, supports_responses: true },
      ],
    },
  ],
};

test.beforeEach(async ({ page }) => {
  await page.route("**/api/models", (route) => route.fulfill({ json: catalog }));
});

test("searches catalogs in Chat and selects a runnable model", async ({ page }) => {
  await page.goto("/");
  const trigger = modelPicker(page);
  await expect(trigger).toHaveText("gpt-6-luna");
  await trigger.click();
  const picker = page.getByRole("dialog", { name: "Select model" });
  const search = picker.getByRole("searchbox", { name: "Search models" });
  const router = picker.getByRole("region", { name: "OpenRouter" });
  await expect(search).toBeFocused();
  await expect(picker.getByRole("region", { name: "OpenAI" })).toBeVisible();
  await search.fill("openrouter vendor/example");
  await expect(router.getByText("Text only")).toBeVisible();
  await expect(router.getByRole("button", { name: "Example Agent" })).toBeEnabled();
  await expect(picker.getByRole("button", { name: "gpt-6-luna" })).toBeHidden();
  await search.fill("nonexistent");
  await expect(picker.getByRole("status")).toHaveText("No models match your search.");
  await search.fill("mini");
  await picker.getByRole("button", { name: "gpt-5.4-mini" }).click();
  await expect(picker).toBeHidden();
  await expect(trigger).toHaveText("gpt-5.4-mini");
  await expect(trigger).toBeFocused();
});

test("opens the same catalogs from Compare settings and returns focus on Escape", async ({ page }) => {
  await page.goto("/compare");
  await page.getByRole("button", { name: "Agent B settings" }).click();
  const settings = page.getByRole("dialog", { name: "Agent B settings" });
  const trigger = modelPicker(settings);
  await trigger.click();
  const picker = page.getByRole("dialog", { name: "Select model" });
  await expect(picker.getByRole("region", { name: "OpenRouter" })).toBeVisible();
  await picker.getByRole("searchbox").press("Escape");
  await expect(picker).toBeHidden();
  await expect(settings).toBeVisible();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await picker.getByRole("button", { name: "gpt-6-luna" }).click();
  await settings.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByRole("region", { name: "Agent B" }).getByText("gpt-6-luna")).toBeVisible();
});
