import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { AppearanceControl } from "./AppearanceControl";
import { getSession, openLogin, signIn, signOut, workspacePath, type Session } from "./auth";
import { WorkspaceIcon } from "./WorkspaceIcon";
import "./auth.css";

function LoginPage({ destination }: { destination: string }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await signIn(username, password);
      location.replace(destination);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not sign in. Try again.");
      setBusy(false);
    }
  }

  return (
    <main className="sign-in">
      <div className="sign-in-appearance"><AppearanceControl /></div>
      <section className="sign-in-panel" aria-labelledby="sign-in-title">
        <div className="sign-in-brand">
          <span className="brand-mark" aria-hidden="true"><i /><i /><i /></span>
          <span>Clear Sky</span>
        </div>
        <h1 id="sign-in-title">Sign in</h1>
        <form onSubmit={(event) => void submit(event)}>
          <label htmlFor="username">Username</label>
          <input id="username" name="username" autoComplete="username" autoCapitalize="none"
            spellCheck={false} maxLength={128} required value={username}
            onChange={(event) => setUsername(event.target.value)} />
          <label htmlFor="password">Password</label>
          <input id="password" name="password" type="password" autoComplete="current-password"
            required value={password} onChange={(event) => setPassword(event.target.value)} />
          {error && <p role="alert" className="sign-in-error">{error}</p>}
          <button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        </form>
      </section>
    </main>
  );
}

export function SignOutButton() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function leave() {
    setBusy(true);
    setError("");
    try {
      await signOut();
    } catch {
      setError("Could not sign out. Try again.");
      setBusy(false);
    }
  }

  return (
    <div className="sign-out">
      <button className="icon-button" type="button" disabled={busy}
        aria-label="Sign out" title="Sign out" onClick={() => void leave()}>
        <WorkspaceIcon name="logout" />
      </button>
      {error && <p className="sign-out-error" role="alert">{error}</p>}
    </div>
  );
}

export function SessionGate({ children }: { children: (session: Session) => ReactNode }) {
  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const [error, setError] = useState("");
  const loginPage = location.pathname.replace(/\/$/, "") === "/login";
  const destination = workspacePath(new URLSearchParams(location.search).get("next"));

  useEffect(() => {
    const request = new AbortController();
    void getSession(request.signal).then((saved) => {
      if (request.signal.aborted) return;
      if (saved && loginPage) location.replace(destination);
      else if (!saved && !loginPage) openLogin();
      else setSession(saved);
    }).catch(() => {
      if (!request.signal.aborted) setError("Could not check your session.");
    });
    function restore(event: PageTransitionEvent) {
      if (event.persisted) location.reload();
    }
    window.addEventListener("pageshow", restore);
    return () => {
      request.abort();
      window.removeEventListener("pageshow", restore);
    };
  }, [loginPage, destination]);

  if (session) return children(session);
  if (loginPage && session === null) return <LoginPage destination={destination} />;
  return (
    <main className="sign-in">
      {error ? (
        <div className="sign-in-check">
          <p role="alert">{error}</p>
          <button type="button" onClick={() => location.reload()}>Try again</button>
        </div>
      ) : <p role="status">Checking your session…</p>}
    </main>
  );
}
