import { useEffect, useRef, useState, type FormEvent } from "react";
import { ProviderSettingsLink } from "./ProviderSettings";
import { AppearanceControl } from "./AppearanceControl";
import { CompareArtifact, CompareSettings, type ArtifactSelection } from "./CompareDialogs";
import { activeRun, CompareLane, laneFrom, type LaneState } from "./CompareLane";
import {
  comparisonUrl, listComparisons, loadComparison, sideNames, sides, streamComparison,
  type AgentSettings, type Comparison, type ComparisonSummary, type Pair, type Side,
} from "./comparison";
import { isRunFinished, loadModels, modelCanUseMcp, modelCanUseTools, modelSelectionFor, reasoningFor, retryReply, selectableModelGroup, stopRun, updateRunActivity, type ArtifactVersion, type CsvAttachment, type ModelCatalog, type ModelRun, type ReplyEvent } from "./conversation";
import { CsvAttachmentControl } from "./CsvAttachmentControl";
import { listMcpServers, type McpServer } from "./McpSettings";
import { SignOutButton } from "./SessionGate";
import { WorkspaceIcon } from "./WorkspaceIcon";
import "./compare.css";

function settingsFor(catalog: ModelCatalog, last: ModelRun | undefined, side: Side, isOwner: boolean): AgentSettings {
  const selection = modelSelectionFor(catalog, last, side);
  const mcpServerId = last?.settings?.mcp_server_id;
  return {
    ...selection,
    system_prompt: last?.system_prompt ?? null,
    reasoning_effort: reasoningFor(catalog, selection)?.efforts.find((effort) => effort === last?.settings?.reasoning_effort),
    mcp_server_id: isOwner && typeof mcpServerId === "string" ? mcpServerId : undefined,
  };
}

function replaceSide<T>(pair: Pair<T>, side: Side, value: T): Pair<T> {
  return side === 0 ? [value, pair[1]] : [pair[0], value];
}

function savedLanes(saved: Comparison, previous: Pair<LaneState>): Pair<LaneState> {
  function restore(side: Side) {
    const lane = laneFrom(saved.lanes[side]);
    return { ...lane, stopping: Boolean(activeRun(lane)) && previous[side].stopping, error: previous[side].error };
  }
  return [restore(0), restore(1)];
}

function applyReply(lane: LaneState, event: ReplyEvent): LaneState {
  switch (event.type) {
    case "start":
      return {
        ...lane, id: event.conversation_id, csv: event.csv_file,
        messages: lane.messages.some((message) => message.id === event.message.id)
          ? lane.messages : [...lane.messages, event.message],
        runs: [...lane.runs, event.run], reply: "", tool: null, error: "",
      };
    case "delta":
      return { ...lane, reply: lane.reply + event.text };
    case "tool_started":
      return { ...lane, tool: event.action, reply: event.action === "summarize_csv" ? "" : lane.reply };
    case "run_steps":
    case "reasoning_summary":
      return { ...lane, runs: updateRunActivity(lane.runs, event) };
    default:
      return {
        ...lane, reply: "", tool: null, stopping: false,
        messages: event.message ? [...lane.messages, event.message] : lane.messages,
        runs: lane.runs.map((run) => run.id === event.run_id ? event.run : run),
      };
  }
}

export function ComparePage({ isOwner }: { isOwner: boolean }) {
  const [initialId] = useState(() => new URLSearchParams(location.search).get("comparison"));
  const [comparison, setComparison] = useState<ComparisonSummary | null>(null);
  const [recent, setRecent] = useState<ComparisonSummary[]>([]);
  const [lanes, setLanes] = useState<Pair<LaneState>>(() => [laneFrom(), laneFrom()]);
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [mcpServers, setMcpServers] = useState<McpServer[] | "loading" | "error">("loading");
  const [agents, setAgents] = useState<Pair<AgentSettings> | null>(null);
  const [draft, setDraft] = useState("");
  const composer = useRef<HTMLTextAreaElement>(null);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [retrying, setRetrying] = useState<Side | null>(null);
  const [error, setError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [pendingCsv, setPendingCsv] = useState<CsvAttachment | null>(null);
  const [readingCsv, setReadingCsv] = useState(false);
  const [mobileLane, setMobileLane] = useState<Side>(0);
  const [settingsSide, setSettingsSide] = useState<Side | null>(null);
  const [artifact, setArtifact] = useState<ArtifactSelection | null>(null);
  const [revisions, setRevisions] = useState<Pair<ArtifactVersion | null>>([null, null]);
  const comparisonId = comparison?.id ?? null;
  const running = lanes.some(activeRun);
  const recovering = running && !sending && retrying === null;
  const busy = sending || retrying !== null || running || readingCsv;
  const modelGroups = agents?.map((agent) => selectableModelGroup(catalog, agent));
  const readyToRun = modelGroups?.every(Boolean) ?? false;
  const canUseTools = agents?.every((agent) => modelCanUseTools(catalog, agent)) ?? false;
  const hasRevision = revisions.some(Boolean);
  const revisionNeedsTools = agents !== null && sides.some(
    (side) => revisions[side] !== null && !modelCanUseTools(catalog, agents[side]),
  );
  const mcpNeedsTools = agents ? sides.find(
    (side) => agents[side].mcp_server_id && !modelCanUseMcp(catalog, agents[side]),
  ) : undefined;
  const sharedCsv = lanes[0].csv ?? lanes[1].csv;

  function updateLane(side: Side, update: (lane: LaneState) => LaneState) {
    setLanes((previous) => replaceSide(previous, side, update(previous[side])));
  }

  function reusePrompt(content: string) {
    setDraft((current) => current.trim() ? `${current}\n\n${content}` : content);
    composer.current?.focus();
  }

  function reviseFile(side: Side, version: ArtifactVersion) {
    setRevisions((current) => replaceSide(current, side, version));
    composer.current?.focus();
  }

  useEffect(() => {
    const request = new AbortController();
    void Promise.all([
      loadModels(request.signal), initialId ? loadComparison(initialId, request.signal) : null,
    ]).then(([models, saved]) => {
      if (request.signal.aborted) return;
      setCatalog(models);
      setAgents([
        settingsFor(models, saved?.lanes[0].model_runs.at(-1), 0, isOwner),
        settingsFor(models, saved?.lanes[1].model_runs.at(-1), 1, isOwner),
      ]);
      if (saved) {
        setComparison(saved);
        setLanes([laneFrom(saved.lanes[0]), laneFrom(saved.lanes[1])]);
      }
    }).catch((cause: unknown) => {
      if (!request.signal.aborted) setError(cause instanceof Error ? cause.message : "Could not open Compare.");
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    void listComparisons(request.signal).then((items) => {
      if (!request.signal.aborted) {
        setRecent((current) => [...current, ...items.filter((item) => !current.some(({ id }) => id === item.id))]);
      }
    }).catch(() => {
      if (!request.signal.aborted) setHistoryError("Could not load saved comparisons.");
    });
    if (isOwner) {
      void listMcpServers(request.signal).then((servers) => {
        if (!request.signal.aborted) setMcpServers(servers);
      }).catch(() => {
        if (!request.signal.aborted) setMcpServers("error");
      });
    }
    return () => request.abort();
  }, [initialId, isOwner]);

  useEffect(() => {
    if (!comparisonId || !recovering) return;
    const id = comparisonId;
    const request = new AbortController();
    let timer: number;
    async function refresh() {
      const saved = await loadComparison(id, request.signal).catch(() => null);
      if (request.signal.aborted) return;
      if (saved) {
        setLanes((previous) => savedLanes(saved, previous));
        if (!saved.lanes.some((lane) => lane.model_runs.some((run) => run.status === "running"))) return;
      }
      timer = window.setTimeout(() => void refresh(), 350);
    }
    timer = window.setTimeout(() => void refresh(), 350);
    return () => {
      request.abort();
      window.clearTimeout(timer);
    };
  }, [comparisonId, recovering]);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const content = draft.trim();
    if (loading || busy || !agents || !readyToRun || revisionNeedsTools || mcpNeedsTools !== undefined ||
      (pendingCsv && (!canUseTools || hasRevision)) || !content) return;
    setSending(true);
    setDraft("");
    setError("");
    setLanes(([left, right]) => [{ ...left, error: "" }, { ...right, error: "" }]);
    const finished: Pair<boolean> = [false, false];
    let acceptedId: string | null = null;
    let reconcile = false;
    try {
      for await (const update of streamComparison({
        comparison_id: comparisonId, content, agents: [
          { ...agents[0], revision_artifact_id: revisions[0]?.artifact_id },
          { ...agents[1], revision_artifact_id: revisions[1]?.artifact_id },
        ], csv_attachment: pendingCsv ?? undefined,
      })) {
        if (update.type === "comparison") {
          const saved = update.comparison;
          acceptedId = saved.id;
          setComparison(saved);
          setPendingCsv(null);
          setRevisions([null, null]);
          setRecent((items) => [saved, ...items.filter((item) => item.id !== saved.id)]);
          history.replaceState(null, "", comparisonUrl(saved.id));
        } else if (update.type === "lane_error") {
          reconcile = true;
          finished[update.lane] = true;
          updateLane(update.lane, (lane) => ({
            ...lane, reply: "", error: "This reply stopped before it finished.",
          }));
        } else {
          finished[update.lane] = isRunFinished(update.event);
          updateLane(update.lane, (lane) => applyReply(lane, update.event));
        }
      }
      if (!finished.every(Boolean)) throw new Error("The reply stream closed. Check both lanes before continuing.");
    } catch (cause) {
      if (acceptedId) reconcile = true;
      else setDraft(content);
      setError(cause instanceof Error ? cause.message : "Could not send to both agents.");
    } finally {
      if (reconcile && acceptedId) {
        const saved = await loadComparison(acceptedId).catch(() => null);
        if (saved) setLanes((previous) => savedLanes(saved, previous));
      }
      setSending(false);
    }
  }

  async function stop(side: Side) {
    const run = activeRun(lanes[side]);
    if (!run || lanes[side].stopping) return;
    updateLane(side, (lane) => ({ ...lane, stopping: true }));
    try {
      await stopRun(run.id);
    } catch (cause) {
      updateLane(side, (lane) => ({
        ...lane, stopping: false,
        error: cause instanceof Error ? cause.message : "Could not stop the reply.",
      }));
    }
  }

  async function retry(side: Side) {
    const run = lanes[side].runs.at(-1);
    if (!comparisonId || busy || run?.status !== "failed") return;
    setRetrying(side);
    updateLane(side, (lane) => ({ ...lane, error: "" }));
    try {
      for await (const event of retryReply(run.id)) {
        updateLane(side, (lane) => applyReply(lane, event));
        if (isRunFinished(event)) return;
      }
      throw new Error("The retry stream closed before the reply finished.");
    } catch (cause) {
      const saved = await loadComparison(comparisonId).catch(() => null);
      updateLane(side, (lane) => ({
        ...(saved ? laneFrom(saved.lanes[side]) : { ...lane, reply: "", tool: null }),
        error: cause instanceof Error ? cause.message : "Could not retry this lane.",
      }));
    } finally {
      setRetrying(null);
    }
  }

  const stopAvailable = sides.some((side) => activeRun(lanes[side]) && !lanes[side].stopping);
  const choices = comparison && !recent.some((item) => item.id === comparison.id) ? [comparison, ...recent] : recent;

  return (
    <div className="app compare-app">
      <header className="compare-topbar">
        <a className="compare-brand" href="/">
          <span className="brand-mark" aria-hidden="true"><i /><i /><i /></span>
          Clear Sky
        </a>
        <span className="compare-breadcrumb">Compare</span>
        <div className="compare-navigation">
          <select aria-label="Saved comparisons" value={comparisonId ?? ""} onChange={(event) => {
            if (event.target.value) location.assign(comparisonUrl(event.target.value));
          }}>
            <option value="" disabled>Saved comparisons</option>
            {choices.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
          </select>
          <a className="icon-button" href="/compare" aria-label="New comparison" title="New comparison">
            <WorkspaceIcon name="plus" />
          </a>
          {isOwner && <ProviderSettingsLink />}
          <AppearanceControl />
          <SignOutButton />
        </div>
      </header>
      <main className="compare-workspace" data-mobile-lane={mobileLane}>
        <header className="compare-heading">
          <h1>{comparison?.title ?? "Compare agents"}</h1>
          <p>One composer for both agents</p>
          {historyError && <p role="status">{historyError}</p>}
        </header>
        <div className="compare-mobile-lanes" role="group" aria-label="Visible agent">
          {sides.map((side) => <button key={side} type="button" className="compare-button"
            aria-pressed={mobileLane === side} onClick={() => setMobileLane(side)}>{sideNames[side]}</button>)}
        </div>
        <div className="compare-lanes">
          {sides.map((side) => {
            const settings = retrying === side && catalog
              ? settingsFor(catalog, lanes[side].runs.at(-1), side, isOwner)
              : agents?.[side];
            const mcpServer = Array.isArray(mcpServers)
              ? mcpServers.find(({ id }) => id === settings?.mcp_server_id)
              : undefined;
            return (
              <CompareLane key={side} side={side} lane={lanes[side]} settings={settings} catalog={catalog}
                mcpServerName={settings?.mcp_server_id ? mcpServer?.name ?? "Saved MCP server" : undefined}
                canEdit={Boolean(agents) && !busy} selectedVersion={artifact?.side === side ? artifact.version.id : undefined}
                canRetry={!busy} retrying={retrying === side} onRetry={() => void retry(side)}
                onSettings={() => setSettingsSide(side)} onStop={() => void stop(side)}
                onArtifact={(version) => setArtifact({ side, version })} onReuse={reusePrompt}
                onRevise={(version) => reviseFile(side, version)}
                canRevise={!loading && !busy && !pendingCsv && Boolean(agents && modelCanUseTools(catalog, agents[side]))} />
            );
          })}
        </div>
        <footer className="composer-wrap compare-composer-wrap">
          <form className="composer" onSubmit={(event) => void send(event)}>
            {loading && <p role="status">Opening Compare…</p>}
            {error && <p role="alert">{error}</p>}
            {catalog && !readyToRun && <p role="status">Choose an available model for each agent.</p>}
            {pendingCsv && !canUseTools && <p role="status">Both agents need a model that can use tools to send a CSV.</p>}
            {revisionNeedsTools && <p role="status">Choose a model that can use tools to revise the file.</p>}
            {mcpNeedsTools !== undefined && <p role="status">Choose a model that supports MCP tools in {sideNames[mcpNeedsTools]} settings.</p>}
            {sending && !running && <p role="status">Starting both agents…</p>}
            {sides.map((side) => {
              const version = revisions[side];
              return version && <div className="revision-target" key={side}>
                <span>{sideNames[side]} · Revising {version.title}</span>
                <button type="button" aria-label={`Clear ${sideNames[side]} revision`} disabled={busy}
                  onClick={() => setRevisions((current) => replaceSide(current, side, null))}>Clear</button>
              </div>;
            })}
            <label className="visually-hidden" htmlFor="compare-message">Message both agents</label>
            <textarea id="compare-message" ref={composer} rows={2} placeholder={comparison ? "Ask both agents a follow-up…" : "Send the same prompt to both agents…"}
              value={draft} onChange={(event) => setDraft(event.target.value)}
              disabled={loading || !agents} onKeyDown={(event) => {
                if (event.key !== "Enter" || !event.metaKey || event.altKey || event.ctrlKey ||
                  event.shiftKey || event.nativeEvent.isComposing) return;
                event.preventDefault();
                if (!event.repeat) event.currentTarget.form?.requestSubmit();
              }} />
            <div className="compare-composer-controls">
              <CsvAttachmentControl attached={sharedCsv} pending={pendingCsv} disabled={loading || busy || hasRevision || (!canUseTools && !pendingCsv)}
                loading={readingCsv} onChange={setPendingCsv} onLoading={setReadingCsv} onError={setError} />
              {retrying === null && (sending || running)
                ? <button type="button" className="compare-button" disabled={!stopAvailable}
                  onClick={() => { void Promise.all(sides.map(stop)); }}>Stop both</button>
                : <button type="submit" className="compare-primary" aria-keyshortcuts="Meta+Enter"
                  disabled={loading || busy || !readyToRun || revisionNeedsTools || mcpNeedsTools !== undefined || Boolean(pendingCsv && !canUseTools) || !draft.trim()}>
                  Send to both <WorkspaceIcon name="send" />
                </button>}
            </div>
          </form>
        </footer>
      </main>
      {settingsSide !== null && agents && catalog && (
        <CompareSettings side={settingsSide} initial={agents[settingsSide]} catalog={catalog}
          mcpServers={isOwner ? mcpServers : undefined}
          onSave={(updated) => setAgents(replaceSide(agents, settingsSide, updated))}
          onClose={() => setSettingsSide(null)} />
      )}
      {artifact && <CompareArtifact selection={artifact} lanes={lanes} onSelect={setArtifact} onClose={() => setArtifact(null)} />}
    </div>
  );
}
