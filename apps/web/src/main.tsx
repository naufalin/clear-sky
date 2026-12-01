import { Fragment, useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";

import {
  loadConversation, loadModels, stopRun, streamReply,
  type ArtifactVersion, type Message, type ModelCatalog, type ModelRun,
} from "./conversation";
import { ArtifactPreview } from "./ArtifactPreview";
import { ArtifactWorkspace, NARROW_ARTIFACT_LAYOUT, type ArtifactView } from "./ArtifactWorkspace";
import { ConversationHistory } from "./ConversationHistory";
import { ModelRunDetails } from "./ModelRunDetails";
import { ReplyMarkdown } from "./ReplyMarkdown";
import "./styles.css";

function App() {
  const [initialId] = useState(
    () => new URLSearchParams(window.location.search).get("conversation") || null,
  );
  const [conversationId, setConversationId] = useState(initialId);
  const [messages, setMessages] = useState<Message[]>([]);
  const [runs, setRuns] = useState<ModelRun[]>([]);
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [model, setModel] = useState("");
  const [systemPrompt, setSystemPrompt] = useState("");
  const [draft, setDraft] = useState("");
  const [revision, setRevision] = useState<ArtifactVersion | null>(null);
  const [reply, setReply] = useState("");
  const [loading, setLoading] = useState(true);
  const [unavailable, setUnavailable] = useState(false);
  const [sending, setSending] = useState(false);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  const [error, setError] = useState("");
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyRefresh, setHistoryRefresh] = useState(0);
  const [artifactOpen, setArtifactOpen] = useState(false);
  const [artifactVersionId, setArtifactVersionId] = useState<string | null>(null);
  const [artifactView, setArtifactView] = useState<ArtifactView>("preview");
  const transcript = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const artifactsButton = useRef<HTMLButtonElement>(null);
  const followLatest = useRef(true);
  const waitingForRun = !sending && runs.some((run) => run.status === "running");
  const versions = messages.flatMap((message) => message.artifacts);
  const selectedArtifact = versions.find((version) => version.id === artifactVersionId) ?? versions.at(-1);
  const showArtifacts = artifactOpen && conversationId !== null && selectedArtifact !== undefined;

  function openArtifact(artifact: ArtifactVersion) {
    setArtifactVersionId(artifact.id);
    setArtifactView("preview");
    setArtifactOpen(true);
  }

  function closeArtifacts() {
    setArtifactOpen(false);
    artifactsButton.current?.focus();
  }

  function reviseArtifact(artifact: ArtifactVersion) {
    setRevision(artifact);
    if (window.matchMedia(NARROW_ARTIFACT_LAYOUT).matches) {
      setArtifactOpen(false);
      requestAnimationFrame(() => composer.current?.focus());
    } else {
      composer.current?.focus();
    }
  }

  useEffect(() => {
    const request = new AbortController();
    void Promise.all([
      loadModels(request.signal),
      initialId ? loadConversation(initialId, request.signal) : null,
    ]).then(([available, conversation]) => {
      setCatalog(available);
      const lastRun = conversation?.model_runs.at(-1);
      setModel(lastRun && available.models.includes(lastRun.model) ? lastRun.model : available.models[0]);
      setSystemPrompt(lastRun?.system_prompt ?? "");
      setMessages(conversation?.messages ?? []);
      setRuns(conversation?.model_runs ?? []);
    }).catch((cause: unknown) => {
      if (request.signal.aborted) return;
      setUnavailable(true);
      setError(cause instanceof Error ? cause.message : "Could not open the playground.");
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [initialId]);

  useEffect(() => {
    if (!conversationId || !waitingForRun) return;
    const id = conversationId;
    const request = new AbortController();
    let timer: number;

    async function refresh() {
      const saved = await loadConversation(id, request.signal).catch(() => null);
      if (request.signal.aborted) return;
      if (saved) {
        setMessages(saved.messages);
        setRuns(saved.model_runs);
        if (!saved.model_runs.some((run) => run.status === "running")) return;
      }
      timer = window.setTimeout(() => void refresh(), 350);
    }

    timer = window.setTimeout(() => void refresh(), 350);
    return () => {
      request.abort();
      window.clearTimeout(timer);
    };
  }, [conversationId, waitingForRun]);

  useEffect(() => {
    const element = transcript.current;
    if (element && followLatest.current) element.scrollTop = element.scrollHeight;
  }, [messages, reply, runs]);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const content = draft.trim();
    if (!content || !model || cannotSend) return;
    followLatest.current = true;
    setSending(true);
    setDraft("");
    setError("");

    let runId: string | null = null;
    let savedId = conversationId;
    try {
      for await (const update of streamReply({
        conversation_id: conversationId,
        content,
        model,
        system_prompt: systemPrompt || null,
        revision_artifact_id: revision?.artifact_id,
      })) {
        if (update.type === "start") {
          runId = update.run_id;
          setRevision(null);
          savedId = update.conversation_id;
          setActiveRunId(runId);
          setConversationId(savedId);
          setHistoryRefresh((value) => value + 1);
          const url = new URL(window.location.href);
          url.searchParams.set("conversation", savedId);
          window.history.replaceState(null, "", url);
          setMessages((previous) => [...previous, update.message]);
          setRuns((previous) => [...previous, update.run]);
        } else if (update.run_id === runId) {
          if (update.type === "delta") {
            setReply((previous) => previous + update.text);
            continue;
          }
          setReply("");
          setRuns((previous) => previous.map((run) => run.id === runId ? update.run : run));
          if (update.message) {
            const response = update.message;
            setMessages((previous) => [...previous, response]);
            const artifact = response.artifacts.at(-1);
            if (artifact) openArtifact(artifact);
          }
          return;
        }
      }
      throw new Error("The reply stream closed. Check the saved conversation before continuing.");
    } catch (cause) {
      if (!runId) setDraft(content);
      setError(cause instanceof Error ? cause.message : "Could not send the message.");
      // The server can save the reply before the connection closes.
      if (runId && savedId) {
        const saved = await loadConversation(savedId).catch(() => null);
        if (saved) {
          setMessages(saved.messages);
          setRuns(saved.model_runs);
          const savedRun = saved.model_runs.find((run) => run.id === runId);
          const artifact = saved.messages.find((message) => message.id === savedRun?.assistant_message_id)
            ?.artifacts.at(-1);
          if (artifact) openArtifact(artifact);
        }
      }
    } finally {
      if (runId) setHistoryRefresh((value) => value + 1);
      setReply("");
      setActiveRunId(null);
      setStopping(false);
      setSending(false);
    }
  }

  async function stop() {
    if (!activeRunId || stopping) return;
    setStopping(true);
    try {
      await stopRun(activeRunId);
    } catch (cause) {
      setStopping(false);
      setError(cause instanceof Error ? cause.message : "Could not stop the model run.");
    }
  }

  const cannotSend = loading || unavailable || sending || waitingForRun;
  const runsByMessage = new Map<number, ModelRun[]>();
  for (const run of runs) {
    const messageId = run.assistant_message_id ?? run.user_message_id;
    const messageRuns = runsByMessage.get(messageId) ?? [];
    messageRuns.push(run);
    runsByMessage.set(messageId, messageRuns);
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <h1>Clear Sky</h1>
          {catalog && <span className="provider">{catalog.provider}</span>}
          <div className="topbar-actions">
            {selectedArtifact && (
              <button
                ref={artifactsButton}
                type="button"
                className="artifacts-toggle"
                aria-expanded={showArtifacts}
                aria-controls={showArtifacts ? "artifact-workspace" : undefined}
                onClick={() => {
                  setHistoryOpen(false);
                  setArtifactOpen((value) => !value);
                }}
              >Artifacts</button>
            )}
            <button
              type="button"
              className="history-toggle"
              aria-expanded={historyOpen && !showArtifacts}
              aria-controls="conversation-history"
              onClick={() => {
                setArtifactOpen(false);
                setHistoryOpen((value) => !value);
              }}
            >Conversations</button>
          </div>
        </div>
      </header>
      <div className="workspace-layout" data-artifact-open={showArtifacts}>
        <ConversationHistory activeId={conversationId} open={historyOpen} refresh={historyRefresh} />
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
                <Fragment key={message.id}>
                  <article className={`message ${message.role}`}>
                    <strong className="message-author">{message.role === "user" ? "You" : "Assistant"}</strong>
                    {message.role === "assistant" ? <ReplyMarkdown content={message.content} /> : <p>{message.content}</p>}
                  </article>
                  {conversationId && message.artifacts.map((artifact) => (
                    <ArtifactPreview
                      key={artifact.id}
                      artifact={artifact}
                      open={showArtifacts && artifact.id === selectedArtifact?.id && artifactView === "preview"}
                      onOpen={() => openArtifact(artifact)}
                      disabled={cannotSend}
                      onRevise={() => reviseArtifact(artifact)}
                    />
                  ))}
                  {runsByMessage.get(message.id)?.map((run) => (
                    <Fragment key={run.id}>
                      {run.tool_error && <p className="tool-error" role="alert">{run.tool_error}</p>}
                      <ModelRunDetails run={run} />
                    </Fragment>
                  ))}
                </Fragment>
              ))}
              {reply && (
                <article className="message">
                  <strong className="message-author">Assistant</strong>
                  <ReplyMarkdown content={reply} />
                </article>
              )}
            </div>
          </div>
          <form className="composer" onSubmit={(event) => void send(event)}>
            {loading && <p role="status">Opening playground…</p>}
            {waitingForRun && <p role="status">Waiting for the active model run…</p>}
            {sending && <p role="status">{stopping ? "Stopping reply…" : "Generating reply…"}</p>}
            {error && <p role="alert">{error}</p>}
            {catalog && (
              <div className="run-settings">
                <div className="model-select">
                  <label htmlFor="model">Model</label>
                  <select id="model" value={model} onChange={(event) => setModel(event.target.value)}
                    disabled={cannotSend}
                  >
                    {catalog.models.map((option) => <option key={option}>{option}</option>)}
                  </select>
                </div>
                <details className="system-prompt">
                  <summary>System prompt</summary>
                  <textarea
                    aria-label="System prompt"
                    rows={2}
                    value={systemPrompt}
                    onChange={(event) => setSystemPrompt(event.target.value)}
                    disabled={cannotSend}
                  />
                </details>
              </div>
            )}
            {revision && (
              <div className="revision-target">
                <span>Revising {revision.title}</span>
                <button type="button" onClick={() => setRevision(null)}>Clear</button>
              </div>
            )}
            <label htmlFor="message">Message</label>
            <div className="composer-row">
              <textarea
                id="message"
                ref={composer}
                rows={2}
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                disabled={cannotSend}
              />
              {sending ? (
                <button type="button" onClick={() => void stop()} disabled={!activeRunId || stopping}>
                  Stop
                </button>
              ) : (
                <button type="submit" disabled={cannotSend || !draft.trim()}>Send</button>
              )}
            </div>
          </form>
        </main>
        {artifactOpen && conversationId && selectedArtifact && (
          <ArtifactWorkspace
            conversationId={conversationId}
            versions={versions}
            selected={selectedArtifact}
            view={artifactView}
            onSelect={(version) => setArtifactVersionId(version.id)}
            onView={setArtifactView}
            onClose={closeArtifacts}
            onRevise={reviseArtifact}
            disabled={cannotSend}
          />
        )}
      </div>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
