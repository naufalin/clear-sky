export interface Session {
  id: string;
  username: string;
  is_owner: boolean;
}

export function workspacePath(path: string | null): string {
  if (!path || !path.startsWith("/")) return "/";
  try {
    const url = new URL(path, location.origin);
    const routes = ["/", "/compare", "/settings/providers", "/settings/mcp"];
    if (url.origin === location.origin && routes.includes(url.pathname.replace(/\/$/, "") || "/")) {
      return url.pathname + url.search;
    }
  } catch {
    // Use the main workspace for invalid URLs.
  }
  return "/";
}

export function openLogin() {
  const next = workspacePath(location.pathname + location.search);
  location.replace(`/login?${new URLSearchParams({ next })}`);
}

export async function apiFetch(path: string, options?: RequestInit): Promise<Response> {
  const response = await fetch(path, options);
  if (response.status === 401) openLogin();
  return response;
}

export async function getSession(signal: AbortSignal): Promise<Session | null> {
  const response = await fetch("/api/session", { signal });
  if (response.status === 401) return null;
  if (!response.ok) throw new Error("Could not check your session.");
  return response.json() as Promise<Session>;
}

export async function signIn(username: string, password: string): Promise<void> {
  const response = await fetch("/api/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (response.status === 401) throw new Error("Incorrect username or password.");
  if (response.status === 429) throw new Error("Too many sign-in attempts. Try again later.");
  if (!response.ok) throw new Error("Could not sign in. Try again.");
}

export async function signOut(): Promise<void> {
  const response = await fetch("/api/session", { method: "DELETE" });
  if (!response.ok) throw new Error("Could not sign out. Try again.");
  location.replace("/login");
}
