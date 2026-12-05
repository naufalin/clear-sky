import { request, type FullConfig } from "@playwright/test";

export const browserPassword = "browser-test-password-only";
export const browserSession = "test-results/account-session.json";

export default async function globalSetup(config: FullConfig): Promise<void> {
  const baseURL = config.projects[0].use.baseURL;
  const client = await request.newContext({ baseURL });
  try {
    const response = await client.post("/api/session", {
      headers: { Origin: new URL(baseURL!).origin },
      data: { username: "playwright-owner", password: browserPassword },
    });
    if (!response.ok()) throw new Error(`Could not sign in the browser test account (${response.status()}).`);
    await client.storageState({ path: browserSession });
  } finally {
    await client.dispose();
  }
}
