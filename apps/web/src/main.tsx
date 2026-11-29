import { useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";

import { loadConversation, streamReply, type Message } from "./conversation";
import "./styles.css";

function App() {
  const [initialId] = useState(
    () => new URLSearchParams(window.location.search).get("conversation") || null,
  );
  const [conversationId, setConversationId] = useState(initialId);
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [reply, setReply] = useState("");
  const [loading, setLoading] = useState(Boolean(initialId));
  const [unavailable, setUnavailable] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const transcript = useRef<HTMLDivElement>(null);
  const followLatest = useRef(true);

  useEffect(() => {
    if (!initialId) return;
    const request = new AbortController();
    void loadConversation(initialId, request.signal)
      .then((conversation) => setMessages(conversation.messages))
      .catch((cause: unknown) => {
        if (request.signal.aborted) return;
        setUnavailable(true);
        setError(cause instanceof Error ? cause.message : "Could not open the conversation.");
      })
      .finally(() => {
        if (!request.signal.aborted) setLoading(false);
      });
    return () => request.abort();
  }, [initialId]);

  useEffect(() => {
    const element = transcript.current;
    if (element && followLatest.current) element.scrollTop = element.scrollHeight;
  }, [messages, reply]);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const content = draft.trim();
    if (!content || loading || unavailable || sending) return;
    followLatest.current = true;
    setSending(true);
    setDraft("");
    setError("");

    let runId: string | null = null;
    let finished = false;
    try {
      for await (const update of streamReply(conversationId, content)) {
        if (update.type === "start") {
          runId = update.run_id;
          setConversationId(update.conversation_id);
          const url = new URL(window.location.href);
          url.searchParams.set("conversation", update.conversation_id);
          window.history.replaceState(null, "", url);
          setMessages((previous) => [...previous, update.message]);
        } else if (update.run_id === runId) {
          switch (update.type) {
            case "delta":
              setReply((previous) => previous + update.text);
              break;
            case "completed":
              setReply("");
              setMessages((previous) => [...previous, update.message]);
              finished = true;
              break;
            case "failed":
              setError("The model run failed. Try sending another message.");
              finished = true;
              break;
          }
          if (finished) break;
        }
      }
      if (!finished) {
        throw new Error("The reply was interrupted. Reload the conversation to check for a saved reply.");
      }
    } catch (cause) {
      if (!runId) setDraft(content);
      setError(cause instanceof Error ? cause.message : "Could not send the message.");
    } finally {
      setReply("");
      setSending(false);
    }
  }

  const cannotSend = loading || unavailable || sending;

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <h1>Clear Sky</h1>
          <span className="provider">Deterministic provider</span>
          {conversationId && (
            <a className="new-conversation" href="/">New conversation</a>
          )}
        </div>
      </header>
      <main className="workspace">
        <div
          className="transcript"
          ref={transcript}
          onScroll={({ currentTarget }) => {
            const { scrollHeight, scrollTop, clientHeight } = currentTarget;
            followLatest.current = scrollHeight - scrollTop - clientHeight < 48;
          }}
        >
          {!loading && !unavailable && messages.length === 0 && (
            <div className="empty"><h2>Start a conversation</h2></div>
          )}
          <div className="messages" role="log" aria-label="Conversation">
            {messages.map((message) => (
              <article className={`message ${message.role}`} key={message.id}>
                <strong>{message.role === "user" ? "You" : "Assistant"}</strong>
                <p>{message.content}</p>
              </article>
            ))}
            {reply && (
              <article className="message">
                <strong>Assistant</strong>
                <p>{reply}</p>
              </article>
            )}
          </div>
        </div>
        <form className="composer" onSubmit={(event) => void send(event)}>
          {loading && <p role="status">Opening conversation…</p>}
          {sending && <p role="status">Generating reply…</p>}
          {error && <p role="alert">{error}</p>}
          <label htmlFor="message">Message</label>
          <div className="composer-row">
            <textarea
              id="message"
              rows={2}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              disabled={cannotSend}
            />
            <button type="submit" disabled={cannotSend || !draft.trim()}>Send</button>
          </div>
        </form>
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
