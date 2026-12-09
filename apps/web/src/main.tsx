import { Fragment, useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";

import {
  effortLabels, indexRunHistory, latestFileVersions, loadConversation, loadModels, modelCanUseTools, modelSelectionFor, reasoningFor,
  retryReply, selectableModelGroup, stopRun, streamReply, updateRunActivity,
  type ArtifactVersion, type CsvAttachment, type CsvFile, type Message, type ModelCatalog, type ModelRun,
  type ModelSelection, type ReasoningEffort, type ReplyEvent, type ToolAction,
} from "./conversation";
import { ComparePage } from "./ComparePage";
import { ArtifactDownload, ArtifactPreview } from "./ArtifactPreview";
import { ArtifactWorkspace, NARROW_ARTIFACT_LAYOUT, type ArtifactView } from "./ArtifactWorkspace";
import { ConversationHistory } from "./ConversationHistory";
import { CsvAttachmentControl } from "./CsvAttachmentControl";
import { MessageActions } from "./MessageActions";
import { ModelPicker } from "./ModelPicker";
import { ModelRunDetails } from "./ModelRunDetails";
import { ProviderSettings } from "./ProviderSettings";
import { listMcpServers, McpSettings, type McpServer } from "./McpSettings";
import { ReplyMarkdown } from "./ReplyMarkdown";
import { RunActivity } from "./RunActivity";
import { WorkspaceIcon } from "./WorkspaceIcon";
import { SessionGate } from "./SessionGate";
import "./styles.css";

const narrowSidebarLayout = "(max-width: 47.5rem)";
const sidebarPreference = "clear-sky.sidebar";

function App({ username, isOwner }: { username: string; isOwner: boolean }) {
  const [initialId] = useState(
    () => new URLSearchParams(window.location.search).get("conversation") || null,
  );
  const [conversationId, setConversationId] = useState(initialId);
  const [conversationTitle, setConversationTitle] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [runs, setRuns] = useState<ModelRun[]>([]);
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [mcpServers, setMcpServers] = useState<McpServer[]>([]);
  const [mcpServerId, setMcpServerId] = useState("");
  const [selection, setSelection] = useState<ModelSelection | null>(null);
  const [effort, setEffort] = useState<ReasoningEffort | "">("");
  const [systemPrompt, setSystemPrompt] = useState("");
  const [draft, setDraft] = useState("");
  const [csvFile, setCsvFile] = useState<CsvFile | null>(null);
  const [pendingCsv, setPendingCsv] = useState<CsvAttachment | null>(null);
  const [readingCsv, setReadingCsv] = useState(false);
  const [revision, setRevision] = useState<ArtifactVersion | null>(null);
  const [reply, setReply] = useState("");
  const [loading, setLoading] = useState(true);
  const [unavailable, setUnavailable] = useState(false);
  const [sending, setSending] = useState(false);
  const [toolAction, setToolAction] = useState<ToolAction | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  const [error, setError] = useState("");
  const [narrowSidebar, setNarrowSidebar] = useState(
    () => window.matchMedia(narrowSidebarLayout).matches,
  );
  const [desktopHistoryOpen, setDesktopHistoryOpen] = useState(() => {
    try {
      return window.localStorage.getItem(sidebarPreference) !== "hidden";
    } catch {
      return true;
    }
  });
  const [mobileHistoryOpen, setMobileHistoryOpen] = useState(false);
  const [historyMotion, setHistoryMotion] = useState(false);
  const [historyRefresh, setHistoryRefresh] = useState(0);
  const [artifactOpen, setArtifactOpen] = useState(false);
  const [artifactVersionId, setArtifactVersionId] = useState<string | null>(null);
  const [artifactView, setArtifactView] = useState<ArtifactView>("preview");
  const transcript = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const artifactsButton = useRef<HTMLButtonElement>(null);
  const showHistoryButton = useRef<HTMLButtonElement>(null);
  const hideHistoryButton = useRef<HTMLButtonElement>(null);
  const followLatest = useRef(true);
  const waitingForRun = !sending && runs.some((run) => run.status === "running");
  const versions = messages.flatMap((message) => message.artifacts.filter((artifact) => !artifact.filename));
  const latestFiles = latestFileVersions(messages);
  const selectedArtifact = versions.find((version) => version.id === artifactVersionId) ?? versions.at(-1);
  const showArtifacts = artifactOpen && conversationId !== null && selectedArtifact !== undefined;
  const historyOpen = narrowSidebar ? mobileHistoryOpen : desktopHistoryOpen;
  const historyOverlay = narrowSidebar && historyOpen;
  const reasoning = reasoningFor(catalog, selection);
  const modelGroup = selectableModelGroup(catalog, selection);
  const canUseTools = modelCanUseTools(catalog, selection);
  const mcpServer = mcpServers.find(({ id }) => id === mcpServerId);
  const needsToolProvider = (!canUseTools && Boolean(pendingCsv || revision || mcpServerId))
    || (selection?.provider === "deterministic" && Boolean(mcpServerId));

  function openArtifact(artifact: ArtifactVersion) {
    setHistoryMotion(false);
    setMobileHistoryOpen(false);
    setArtifactVersionId(artifact.id);
    setArtifactView("preview");
    setArtifactOpen(true);
  }

  function closeArtifacts() {
    setArtifactOpen(false);
    requestAnimationFrame(() => artifactsButton.current?.focus());
  }

  function changeHistory(open: boolean, pointer: boolean) {
    if (narrowSidebar) {
      setHistoryMotion(pointer);
      setMobileHistoryOpen(open);
    } else {
      setDesktopHistoryOpen(open);
      try {
        window.localStorage.setItem(sidebarPreference, open ? "visible" : "hidden");
      } catch {
        // The sidebar still works when storage is unavailable.
      }
    }
    requestAnimationFrame(() => (open ? hideHistoryButton : showHistoryButton).current?.focus({ preventScroll: true }));
  }

  useEffect(() => {
    const layout = window.matchMedia(narrowSidebarLayout);
    function update() {
      setNarrowSidebar(layout.matches);
      setHistoryMotion(false);
      setMobileHistoryOpen(false);
    }
    layout.addEventListener("change", update);
    return () => layout.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    if (!historyOverlay) return;
    function dismiss(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setHistoryMotion(false);
      setMobileHistoryOpen(false);
      requestAnimationFrame(() => showHistoryButton.current?.focus({ preventScroll: true }));
    }
    document.addEventListener("keydown", dismiss);
    return () => document.removeEventListener("keydown", dismiss);
  }, [historyOverlay]);

  function reviseArtifact(artifact: ArtifactVersion) {
    setRevision(artifact);
    if (window.matchMedia(NARROW_ARTIFACT_LAYOUT).matches) {
      setArtifactOpen(false);
      requestAnimationFrame(() => composer.current?.focus());
    } else {
      composer.current?.focus();
    }
  }

  function reusePrompt(content: string) {
    setDraft((current) => current.trim() ? `${current}\n\n${content}` : content);
    composer.current?.focus();
  }

  useEffect(() => {
    const request = new AbortController();
    void Promise.all([
      loadModels(request.signal),
      initialId ? loadConversation(initialId, request.signal) : null,
    ]).then(([available, conversation]) => {
      setCatalog(available);
      const lastRun = conversation?.model_runs.at(-1);
      const savedMcpId = lastRun?.settings?.mcp_server_id;
      if (isOwner && typeof savedMcpId === "string") setMcpServerId(savedMcpId);
      const chosen = modelSelectionFor(available, lastRun);
      setSelection(chosen);
      if (lastRun?.model === chosen.model) {
        setEffort(reasoningFor(available, chosen)?.efforts.find(
          (option) => option === lastRun.settings?.reasoning_effort,
        ) ?? "");
      }
      setSystemPrompt(lastRun?.system_prompt ?? "");
      setMessages(conversation?.messages ?? []);
      setRuns(conversation?.model_runs ?? []);
      setCsvFile(conversation?.csv_file ?? null);
      setConversationTitle(conversation?.title ?? "");
    }).catch((cause: unknown) => {
      if (request.signal.aborted) return;
      setUnavailable(true);
      setError(cause instanceof Error ? cause.message : "Could not open the playground.");
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [initialId, isOwner]);

  useEffect(() => {
    if (!isOwner) return;
    const request = new AbortController();
    void listMcpServers(request.signal).then(setMcpServers).catch(() => {
      // The chat can still send requests with built-in tools.
    });
    return () => request.abort();
  }, [isOwner]);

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
        setCsvFile(saved.csv_file);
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

  function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const content = draft.trim();
    if (!content || !selection || !modelGroup || cannotSend || needsToolProvider) return;
    setDraft("");
    void runStream(streamReply({
      conversation_id: conversationId,
      content,
      ...selection,
      system_prompt: systemPrompt || null,
      revision_artifact_id: revision?.artifact_id,
      reasoning_effort: effort || undefined,
      csv_attachment: pendingCsv ?? undefined,
      mcp_server_id: mcpServerId || undefined,
    }), content);
  }

  function retry(run: ModelRun) {
    if (!selection || !modelGroup || cannotSend) return;
    void runStream(retryReply(run.id, { ...selection, reasoning_effort: effort || undefined }));
  }

  async function runStream(stream: AsyncGenerator<ReplyEvent>, newMessage?: string) {
    followLatest.current = true;
    setSending(true);
    setToolAction(null);
    setError("");

    let runId: string | null = null;
    let savedId = conversationId;
    try {
      for await (const update of stream) {
        if (update.type === "start") {
          if (!savedId) setConversationTitle(update.message.content.split("\n", 1)[0].replace(/\s+/g, " ").trim());
          runId = update.run_id;
          savedId = update.conversation_id;
          setActiveRunId(runId);
          setConversationId(savedId);
          setCsvFile(update.csv_file ?? null);
          setHistoryRefresh((value) => value + 1);
          const url = new URL(window.location.href);
          url.searchParams.set("conversation", savedId);
          window.history.replaceState(null, "", url);
          if (newMessage !== undefined) {
            setRevision(null);
            setPendingCsv(null);
            setMessages((previous) => [...previous, update.message]);
          }
          setRuns((previous) => [...previous, update.run]);
        } else if (update.run_id === runId) {
          if (update.type === "delta") {
            setReply((previous) => previous + update.text);
            continue;
          }
          if (update.type === "tool_started") {
            setToolAction(update.action);
            if (update.action === "summarize_csv") setReply("");
            continue;
          }
          if (update.type === "run_steps" || update.type === "reasoning_summary") {
            setRuns((previous) => updateRunActivity(previous, update));
            continue;
          }
          setReply("");
          setRuns((previous) => previous.map((run) => run.id === runId ? update.run : run));
          if (update.message) {
            const response = update.message;
            setMessages((previous) => [...previous, response]);
            const artifact = response.artifacts.filter((version) => !version.filename).at(-1);
            if (artifact) openArtifact(artifact);
          }
          return;
        }
      }
      throw new Error("The reply stream closed. Check the saved conversation before continuing.");
    } catch (cause) {
      if (!runId && newMessage !== undefined) setDraft(newMessage);
      setError(cause instanceof Error ? cause.message : "Could not send the message.");
      // The server can save the reply before the connection closes.
      if (runId && savedId) {
        const saved = await loadConversation(savedId).catch(() => null);
        if (saved) {
          setMessages(saved.messages);
          setRuns(saved.model_runs);
          setCsvFile(saved.csv_file);
          const savedRun = saved.model_runs.find((run) => run.id === runId);
          const artifact = saved.messages.find((message) => message.id === savedRun?.assistant_message_id)
            ?.artifacts.filter((version) => !version.filename).at(-1);
          if (artifact) openArtifact(artifact);
        }
      }
    } finally {
      if (runId) setHistoryRefresh((value) => value + 1);
      setReply("");
      setToolAction(null);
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

  const cannotSend = loading || unavailable || sending || waitingForRun || readingCsv;
  const newChat = conversationId === null;
  const showQuickNav = narrowSidebar || !historyOpen;
  const latestRun = runs.at(-1);
  const runHistory = indexRunHistory(runs);

  return (
    <div className="app">
      <div className="workspace-layout" data-artifact-open={showArtifacts}>
        {narrowSidebar && <button type="button" className="history-backdrop" aria-label="Dismiss sidebar"
          data-motion={historyMotion} data-open={historyOverlay} inert={!historyOverlay} tabIndex={-1}
          onClick={(event) => changeHistory(false, event.detail > 0)} />}
        <ConversationHistory activeId={conversationId} open={historyOpen} motion={historyMotion} refresh={historyRefresh}
          username={username} isOwner={isOwner} waitingForRun={waitingForRun}
          closeButtonRef={hideHistoryButton} onClose={(pointer) => changeHistory(false, pointer)} onRename={setConversationTitle} />
        <main className="workspace" data-new-chat={newChat} inert={historyOverlay}>
          {(showQuickNav || !newChat || selectedArtifact) && <header className="workspace-header">
            {showQuickNav && (
              <div className="workspace-nav">
                <button ref={showHistoryButton} type="button" className="icon-button" aria-label="Show sidebar"
                  title="Show sidebar" aria-expanded={false} aria-controls="conversation-history"
                  onClick={(event) => changeHistory(true, event.detail > 0)}><WorkspaceIcon name="sidebar" /></button>
                <a className="icon-button" href="/" aria-label="New conversation" title="New conversation">
                  <WorkspaceIcon name="plus" />
                </a>
                <a className="icon-button" href="/compare" aria-label="Compare agents" title="Compare agents">
                  <WorkspaceIcon name="compare" />
                </a>
              </div>
            )}
            {!newChat && <h1 className="workspace-title" title={conversationTitle || undefined}>
              {conversationTitle || "Conversation"}
            </h1>}
            {selectedArtifact && (
              <button ref={artifactsButton} type="button" className="artifacts-toggle"
                aria-label="Artifacts" title="Artifacts"
                aria-expanded={showArtifacts} aria-controls={showArtifacts ? "artifact-workspace" : undefined}
                onClick={() => setArtifactOpen((value) => !value)}>
                <WorkspaceIcon name="chart" /><span className="artifacts-toggle-label">Artifacts</span>
              </button>
            )}
          </header>}
          <div
            className="transcript"
            ref={transcript}
            onScroll={({ currentTarget }) => {
              const { scrollHeight, scrollTop, clientHeight } = currentTarget;
              followLatest.current = scrollHeight - scrollTop - clientHeight < 48;
            }}
          >
            <div className="messages" role="log" aria-label="Conversation">
              {messages.map((message) => (
                <Fragment key={message.id}>
                  <article className={`message ${message.role}`}>
                    <div className="message-heading">
                      <strong className="message-author">
                        {message.role === "user"
                          ? <><span className="speaker-mark" aria-hidden="true">Y</span>You</>
                          : <><span className="speaker-mark assistant-mark"><WorkspaceIcon name="sparkle" /></span>Assistant</>}
                      </strong>
                      <MessageActions message={message} onReuse={reusePrompt} reuseDisabled={cannotSend} />
                    </div>
                    {message.role === "assistant" ? <ReplyMarkdown content={message.content} /> : <p>{message.content}</p>}
                  </article>
                  {conversationId && message.artifacts.map((artifact) => artifact.filename ? (
                    <ArtifactDownload key={artifact.id} artifact={artifact} conversationId={conversationId}
                      onRevise={latestFiles.get(artifact.artifact_id) === artifact.id ? () => reviseArtifact(artifact) : undefined}
                      disabled={cannotSend || pendingCsv !== null || !canUseTools} />
                  ) : (
                    <ArtifactPreview
                      key={artifact.id}
                      artifact={artifact}
                      open={showArtifacts && artifact.id === selectedArtifact?.id && artifactView === "preview"}
                      onOpen={() => openArtifact(artifact)}
                      disabled={cannotSend || pendingCsv !== null || !canUseTools}
                      onRevise={() => reviseArtifact(artifact)}
                    />
                  ))}
                  {runHistory.activity.get(message.id)?.map((run) => (
                    <RunActivity key={run.id} run={run}
                      tool={run.id === activeRunId ? toolAction : null}
                      stopping={run.id === activeRunId && stopping}
                      hasReply={run.id === activeRunId && Boolean(reply)}
                      retry={run.status === "failed" && run.id === latestRun?.id ? {
                        label: "Retry failed turn",
                        disabled: cannotSend || !modelGroup,
                        onClick: () => retry(run),
                      } : undefined} />
                  ))}
                  {runHistory.details.get(message.id)?.map((run) => (
                    <ModelRunDetails key={run.id} run={run} conversationId={conversationId}
                      artifacts={message.artifacts} onOpenArtifact={openArtifact} />
                  ))}
                </Fragment>
              ))}
              {reply && (
                <article className="message assistant">
                  <div className="message-heading">
                    <strong className="message-author">
                      <span className="speaker-mark assistant-mark"><WorkspaceIcon name="sparkle" /></span>Assistant
                    </strong>
                  </div>
                  <ReplyMarkdown content={reply} />
                </article>
              )}
            </div>
          </div>
          <div className="composer-wrap">
            {newChat && <h1 className="composer-heading">What are you working on?</h1>}
            <form className="composer" onSubmit={send}>
              {loading && <p role="status">Loading models…</p>}
              {sending && !activeRunId && <p role="status">Starting reply…</p>}
              {error && <p role="alert">{error}</p>}
              {catalog && !modelGroup && <p role="status">Choose an available model to send a message.</p>}
              {needsToolProvider && <p role="status">Choose a model that can use tools to send this request.</p>}
              {revision && (
                <div className="revision-target">
                  <span>Revising {revision.title}</span>
                  <button type="button" onClick={() => setRevision(null)}>Clear</button>
                </div>
              )}
              <label className="visually-hidden" htmlFor="message">Message</label>
              <textarea
                id="message"
                ref={composer}
                rows={1}
                value={draft}
                placeholder={revision ? "Describe the changes…" : conversationId ? "Ask a follow-up…" : "Send a message…"}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key !== "Enter" || !event.metaKey || event.altKey || event.ctrlKey ||
                    event.shiftKey || event.nativeEvent.isComposing) return;
                  event.preventDefault();
                  if (!event.repeat) event.currentTarget.form?.requestSubmit();
                }}
                disabled={cannotSend}
              />
              <div className="composer-toolbar">
                <div className="composer-options">
                  <CsvAttachmentControl
                    attached={csvFile}
                    pending={pendingCsv}
                    disabled={cannotSend || revision !== null || (!canUseTools && !pendingCsv)}
                    loading={readingCsv}
                    onChange={setPendingCsv}
                    onLoading={setReadingCsv}
                    onError={setError}
                  />
                  {catalog && selection && (
                    <div className="run-settings">
                      <ModelPicker catalog={catalog} value={selection} disabled={cannotSend} onChange={(selected) => {
                        if (selected.model === selection.model && selected.provider === selection.provider) return;
                        setSelection(selected);
                        setEffort("");
                      }} />
                      {reasoning && (
                        <div className="model-select">
                          <label className="visually-hidden" htmlFor="reasoning-effort">Reasoning effort</label>
                          <select id="reasoning-effort" value={effort} disabled={cannotSend} onChange={(event) => {
                            setEffort(reasoning.efforts.find((option) => option === event.target.value) ?? "");
                          }}>
                            <option value="">
                              {reasoning.default ? `Default (${effortLabels[reasoning.default]})` : "Model default"}
                            </option>
                            {reasoning.efforts.map((option) => (
                              <option key={option} value={option}>{effortLabels[option]}</option>
                            ))}
                          </select>
                        </div>
                      )}
                    </div>
                  )}
                  {catalog && (
                    (mcpServers.length > 0 || mcpServerId) &&
                    <div className="model-select">
                      <label className="visually-hidden" htmlFor="mcp-server">MCP tools</label>
                      <select id="mcp-server" value={mcpServerId} disabled={cannotSend}
                        onChange={(event) => setMcpServerId(event.target.value)}>
                        <option value="">Tools · Built-in</option>
                        {mcpServerId && !mcpServer && <option value={mcpServerId}>Saved MCP server</option>}
                        {mcpServers.map((server) => <option key={server.id} value={server.id}>{server.name}</option>)}
                      </select>
                    </div>
                  )}
                  {catalog && (
                    <details className="system-prompt">
                      <summary>System prompt <WorkspaceIcon name="chevron" /></summary>
                      <div className="system-prompt-editor">
                        <textarea aria-label="System prompt" rows={3} value={systemPrompt}
                          placeholder="Instructions for this run"
                          onChange={(event) => setSystemPrompt(event.target.value)} disabled={cannotSend} />
                      </div>
                    </details>
                  )}
                </div>
                {sending ? (
                  <button type="button" className="send-button" aria-label="Stop" title="Stop"
                    onClick={() => void stop()} disabled={!activeRunId || stopping}>
                    <WorkspaceIcon name="stop" />
                  </button>
                ) : (
                  <button type="submit" className="send-button" aria-label="Send" title="Send (⌘ Enter)"
                    aria-keyshortcuts="Meta+Enter"
                    disabled={cannotSend || !modelGroup || needsToolProvider || !draft.trim()}><WorkspaceIcon name="send" /></button>
                )}
              </div>
            </form>
          </div>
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
            disabled={cannotSend || pendingCsv !== null || !canUseTools}
          />
        )}
      </div>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <SessionGate>{(session) => {
    const route = window.location.pathname.replace(/\/$/, "");
    if (route === "/compare") return <ComparePage isOwner={session.is_owner} />;
    if (route === "/settings/providers") return <ProviderSettings isOwner={session.is_owner} />;
    if (route === "/settings/mcp") return <McpSettings isOwner={session.is_owner} />;
    return <App username={session.username} isOwner={session.is_owner} />;
  }}</SessionGate>,
);
