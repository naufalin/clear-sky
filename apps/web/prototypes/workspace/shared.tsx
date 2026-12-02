import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { artifactDocument, dollars, readAttachment, regionalSales, seedThreads,
  type Artifact, type Theme, type Thread, type Turn } from "./data";

const icons = {
  plus: "M12 5v14M5 12h14", search: "m20 20-4.5-4.5M17 11a6 6 0 1 1-12 0 6 6 0 0 1 12 0Z",
  chat: "M5 5h14v11H9l-4 3V5Z", sidebar: "M4 5h16v14H4zM9 5v14",
  file: "M6 3h8l4 4v14H6zM14 3v5h4M9 12h6M9 16h6",
  chart: "M5 4v15h15M9 15v-4M13 15V7M17 15v-6", open: "M7 17 17 7M8 7h9v9",
  arrow: "M4 12h15m-6-6 6 6-6 6", down: "m7 10 5 5 5-5", check: "m5 12 4 4L19 6",
  send: "M12 19V5m-6 6 6-6 6 6", stop: "M7 7h10v10H7z",
  code: "m8 7-5 5 5 5m8-10 5 5-5 5m-3-12-2 14",
  clock: "M12 7v5l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
  sliders: "M4 7h16M4 17h16M8 4v6m8 4v6", x: "m6 6 12 12M18 6 6 18",
  download: "M12 4v12m-5-5 5 5 5-5M5 20h14", paperclip: "m8 13 6-6a3 3 0 0 1 4 4l-8 8a5 5 0 0 1-7-7l9-9",
  layers: "m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5m-18 4 9 5 9-5",
  sparkle: "M12 2v4m0 12v4M2 12h4m12 0h4M6 6l3 3m6 6 3 3M18 6l-3 3m-6 6-3 3",
};

type IconName = keyof typeof icons;
export function Icon({ name, size = 17 }: { name: IconName; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={icons[name]} /></svg>;
}

export function Brand() {
  return <div className="brand"><span className="brand-mark" aria-hidden="true"><i /><i /><i /></span><strong>Clear Sky</strong></div>;
}

type Panel = "artifact" | "run";
const models = ["GPT-6 Luna", "GPT-5.4 Mini", "Deterministic"];

export function useWorkspace(theme: Theme) {
  const [threads, setThreads] = useState(seedThreads);
  const [activeId, setActiveId] = useState("regional");
  const [artifactId, setArtifactId] = useState("sales-v2");
  const [runId, setRunId] = useState("sales");
  const [panel, setPanel] = useState<Panel>(theme === "workbench" ? "run" : "artifact");
  const [inspecting, setInspecting] = useState(() => theme !== "notebook" && window.matchMedia("(min-width: 961px)").matches);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [model, setModel] = useState(models[0]);
  const [effort, setEffort] = useState("Low");
  const [systemPrompt, setSystemPrompt] = useState("");
  const [revision, setRevision] = useState(false);
  const [error, setError] = useState("");
  const [stage, setStage] = useState("");
  const [previewMode, setPreviewMode] = useState<"preview" | "source">("preview");
  const work = useRef<{ thread: string; turn: string; timers: number[] } | null>(null);
  const selectedThread = useRef(activeId);
  const composer = useRef<HTMLTextAreaElement>(null);
  const thread = threads.find((item) => item.id === activeId) ?? threads[0];
  const artifact = thread.artifacts.find((item) => item.id === artifactId) ?? thread.artifacts.at(-1);
  const run = thread.turns.find((item) => item.id === runId) ?? thread.turns.at(-1);

  useEffect(() => () => work.current?.timers.forEach((timer) => window.clearTimeout(timer)), []);
  useEffect(() => {
    function dismiss(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setHistoryOpen(false);
        setInspecting(false);
      }
    }
    document.addEventListener("keydown", dismiss);
    return () => document.removeEventListener("keydown", dismiss);
  }, []);

  function update(id: string, edit: (current: Thread) => Thread) {
    setThreads((current) => current.map((item) => item.id === id ? edit(item) : item));
  }

  function openArtifact(id?: string) {
    if (id) setArtifactId(id);
    setPreviewMode("preview");
    if (theme === "notebook") {
      setInspecting(false);
      requestAnimationFrame(() => document.getElementById("inline-artifact")?.scrollIntoView({ block: "nearest" }));
    } else {
      setPanel("artifact");
      setInspecting(true);
    }
  }

  function openRun(id?: string) {
    if (id) setRunId(id);
    setPanel("run");
    setInspecting(true);
  }

  function chooseThread(next: Thread) {
    selectedThread.current = next.id;
    setActiveId(next.id);
    setRunId(next.turns.at(-1)?.id ?? "");
    setArtifactId(next.artifacts.at(-1)?.id ?? "");
    setDraft("");
    setRevision(false);
    setHistoryOpen(false);
    setError("");
    setPreviewMode("preview");
  }

  function newThread() {
    const blank: Thread = {
      id: crypto.randomUUID(), title: "New conversation", when: "Just now", group: "Today",
      artifacts: [], turns: [],
    };
    setThreads((current) => [blank, ...current]);
    chooseThread(blank);
    requestAnimationFrame(() => composer.current?.focus());
  }

  async function attach(file: File) {
    setError("");
    if (!file.name.toLowerCase().endsWith(".csv") || file.size > 256 * 1024) {
      setError("Choose a CSV file up to 256 KiB.");
      return;
    }
    try {
      const attachment = readAttachment(file, await file.text());
      update(thread.id, (current) => ({ ...current, attachment }));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not read the CSV.");
    }
  }

  function removeAttachment() {
    update(thread.id, (current) => ({ ...current, attachment: undefined }));
  }

  function editArtifact() {
    setRevision(true);
    if (window.matchMedia("(max-width: 960px)").matches) setInspecting(false);
    composer.current?.focus();
  }

  function stop() {
    const active = work.current;
    if (!active) return;
    active.timers.forEach((timer) => window.clearTimeout(timer));
    update(active.thread, (current) => ({
      ...current, turns: current.turns.map((turn) => turn.id === active.turn ? { ...turn, outcome: "cancelled" } : turn),
    }));
    work.current = null;
    setStage("");
  }

  const send = (text = draft, failedTurn?: Turn) => {
    const prompt = text.trim();
    if (!prompt || work.current) return;
    const id = failedTurn?.id ?? crypto.randomUUID();
    const makeArtifact = Boolean(failedTurn) || revision || /chart|artifact|dashboard|interactive|compare|visuali[sz]e|HTML|page/i.test(prompt);
    const analyzed = Boolean(thread.attachment);
    const rows = thread.attachment?.regions ?? artifact?.regions ?? regionalSales;
    const nextTurn: Turn = { id, prompt, outcome: "running", usedPython: analyzed, reusedResult: Boolean(failedTurn), model, effort };
    const threadId = thread.id;
    update(threadId, (current) => ({
      ...current, when: "Just now", group: "Today",
      title: current.turns.length ? current.title : prompt.slice(0, 45),
      turns: failedTurn ? current.turns.map((turn) => turn.id === id ? nextTurn : turn) : [...current.turns, nextTurn],
    }));
    setRunId(id);
    setDraft("");
    setError("");
    setRevision(false);
    setStage(failedTurn ? "Generating HTML…" : analyzed ? "Analyzing CSV…" : "Preparing reply…");
    const advance = window.setTimeout(() => setStage(makeArtifact ? "Generating HTML…" : "Preparing reply…"), 430);
    const finish = window.setTimeout(() => {
      const previous = Math.max(0, ...thread.artifacts.map((version) => version.version));
      const nextArtifact = makeArtifact ? {
        id: crypto.randomUUID(), title: artifact?.title ?? "Regional sales", version: previous + 1, regions: rows,
      } : undefined;
      const sum = dollars.format(rows.reduce((total, row) => total + row.amount, 0));
      const leading = rows[0];
      const reply = makeArtifact || analyzed
        ? `The data totals ${sum} across ${rows.length} regions.${leading ? ` ${leading.name} contributes ${dollars.format(leading.amount)}.` : ""}${makeArtifact ? " Use the region filter to explore the saved view." : ""}`
        : /onboard|cohort|retention/i.test(prompt)
          ? "Compare users who signed up in the same week. Track activation before you compare return rates."
          : "Start with one outcome you can measure. Compare the current result with a small change before you expand the scope.";
      const complete: Turn = { ...nextTurn, outcome: "completed", reply, artifactId: nextArtifact?.id };
      update(threadId, (current) => ({
        ...current,
        turns: current.turns.map((turn) => turn.id === id ? complete : turn),
        artifacts: nextArtifact ? [...current.artifacts, nextArtifact] : current.artifacts,
      }));
      if (selectedThread.current === threadId && nextArtifact) openArtifact(nextArtifact.id);
      work.current = null;
      setStage("");
    }, 1150);
    work.current = { thread: threadId, turn: id, timers: [advance, finish] };
  };

  return {
    theme, threads, thread, artifact, run, panel, inspecting, setInspecting, historyOpen, setHistoryOpen,
    draft, setDraft, model, setModel, effort, setEffort, systemPrompt, setSystemPrompt, revision, setRevision,
    error, stage, previewMode, setPreviewMode, composer, chooseThread, newThread, attach, removeAttachment,
    openArtifact, openRun, editArtifact, stop, send, selectArtifact: setArtifactId,
  };
}

export type Workspace = ReturnType<typeof useWorkspace>;

export function History({ workspace: w, onClose, children }: { workspace: Workspace; onClose?: () => void; children?: ReactNode }) {
  const [query, setQuery] = useState("");
  const filtered = w.threads.filter((item) => item.title.toLowerCase().includes(query.trim().toLowerCase()));
  return (
    <nav className="workspace-history" aria-label="Conversations">
      <div className="history-top"><Brand />{onClose && <button type="button" className="icon-button history-close" aria-label="Close conversations" onClick={onClose}><Icon name="x" /></button>}</div>
      <button type="button" className="new-thread" onClick={w.newThread}><Icon name="plus" />New conversation</button>
      <label className="history-search"><Icon name="search" /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search conversations" aria-label="Search conversations" /></label>
      {(["Today", "Earlier"] as const).map((group) => {
        const entries = filtered.filter((item) => item.group === group);
        return entries.length > 0 && (
          <div className="history-group" key={group}>
            <small>{group}</small>
            {entries.map((item) => <button type="button" key={item.id} className="history-entry"
              aria-current={w.thread.id === item.id ? "page" : undefined} onClick={() => w.chooseThread(item)}>
              <Icon name="chat" size={15} /><span>{item.title}</span>
            </button>)}
          </div>
        );
      })}
      {filtered.length === 0 && <p className="no-results">No conversations found.</p>}
      {children}
    </nav>
  );
}

export function HistoryTrigger({ workspace: w, text = false }: { workspace: Workspace; text?: boolean }) {
  return <button type="button" className={text ? "tool-button" : "icon-button mobile-history"}
    aria-label="Open conversations" aria-expanded={w.historyOpen} onClick={() => w.setHistoryOpen(!w.historyOpen)}>
    <Icon name="sidebar" />{text && "Conversations"}
  </button>;
}

export function WorkspaceTitle({ workspace: w, children }: { workspace: Workspace; children?: ReactNode }) {
  return <header className="workspace-title">
    <HistoryTrigger workspace={w} />
    <div className="title-main"><h1>{w.thread.title}</h1><span>{w.thread.when}</span></div>
    {children && <div className="title-actions">{children}</div>}
  </header>;
}

export function Transcript({ workspace: w, embedded = false }: { workspace: Workspace; embedded?: boolean }) {
  const end = useRef<HTMLDivElement>(null);
  const turnCount = w.thread.turns.length;
  useEffect(() => {
    if (turnCount > 1 && w.stage) end.current?.scrollIntoView({ block: "nearest" });
  }, [turnCount, w.stage]);
  if (turnCount === 0) return <div className="transcript-empty"><span className="assistant-mark"><Icon name="sparkle" size={24} /></span><h2>What are you working on?</h2><p>Send a message or attach a CSV to get started.</p><button type="button" className="tool-button" onClick={() => { w.setDraft("Create an interactive sales dashboard."); w.composer.current?.focus(); }}>Create a sales dashboard <Icon name="arrow" size={15} /></button></div>;

  return <div className="conversation-log" role="log" aria-label="Conversation">
    {w.thread.turns.map((turn) => {
      const artifact = w.thread.artifacts.find((item) => item.id === turn.artifactId);
      return <article className="turn" key={turn.id}>
        <div className="prompt-row">
          <div className="speaker"><span className="speaker-dot">Y</span><strong>You</strong></div>
          <p className="user-prompt">{turn.prompt}</p>
        </div>
        <div className="response-row">
          <div className="speaker"><span className="assistant-mark"><Icon name="sparkle" size={15} /></span><strong>Assistant</strong></div>
          {turn.outcome === "running" && <p role="status" className="run-working"><span />{w.stage || "Preparing reply…"}</p>}
          {turn.reply && <p className="assistant-reply">{turn.reply}</p>}
          {turn.outcome === "failed" && <div className="failure-message"><strong>HTML generation failed</strong><p>The CSV result is saved. You can retry the HTML step.</p><button type="button" className="tool-button" onClick={() => w.send(turn.prompt, turn)}>Retry HTML step</button></div>}
          {turn.outcome === "cancelled" && <p className="assistant-reply">You stopped this run.</p>}
          {artifact && !embedded && (
            <button type="button" className="artifact-link" onClick={() => w.openArtifact(artifact.id)}>
              <span className="artifact-icon"><Icon name="chart" size={21} /></span>
              <span><strong>{artifact.title}</strong><small>Interactive HTML · Version {artifact.version}</small></span>
              <Icon name="open" size={16} />
            </button>
          )}
          {turn.outcome !== "running" && <div className="turn-actions">
            <button type="button" className="run-link" onClick={() => w.openRun(turn.id)}>
              <Icon name="layers" size={15} /> Run details <Icon name="arrow" size={13} />
            </button>
            {turn.outcome === "completed" && <small>{turn.reusedResult ? "1 step · 1.18 s" : turn.usedPython ? "3 steps · 1.82 s" : "0.64 s"}</small>}
          </div>}
        </div>
      </article>;
    })}
    <div ref={end} />
  </div>;
}

export function Composer({ workspace: w }: { workspace: Workspace }) {
  const file = useRef<HTMLInputElement>(null);
  const [settings, setSettings] = useState(false);
  const running = Boolean(w.stage);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    w.send();
  };
  return (
    <div className="composer-wrap">
      <form className="composer" onSubmit={submit}>
        {(w.thread.attachment || w.revision) && <div className="attachment-row">
          {w.thread.attachment && <span className="file-chip"><Icon name="file" size={15} /><span>{w.thread.attachment.name}</span>
            <button type="button" disabled={running} aria-label="Remove CSV" onClick={w.removeAttachment}><Icon name="x" size={13} /></button>
          </span>}
          {w.revision && <span className="file-chip"><span>Revising {w.artifact?.title}</span><button type="button" aria-label="Clear revision" onClick={() => w.setRevision(false)}><Icon name="x" size={13} /></button></span>}
        </div>}
        <textarea ref={w.composer} aria-label="Message" value={w.draft} onChange={(event) => w.setDraft(event.target.value)}
          placeholder={w.revision ? "Describe the changes…" : "Ask a follow-up…"} rows={2}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              w.send();
            }
          }} />
        {w.error && <p className="composer-error" role="alert">{w.error}</p>}
        <div className="composer-toolbar">
          <button type="button" className="icon-button attach-button" aria-label="Attach CSV" title="Attach CSV" disabled={running} onClick={() => file.current?.click()}><Icon name="paperclip" /></button>
          <input ref={file} type="file" accept=".csv,text/csv" aria-label="CSV file" hidden onChange={(event) => {
            const picked = event.currentTarget.files?.[0];
            if (picked) void w.attach(picked);
            event.currentTarget.value = "";
          }} />
          <div className="composer-settings">
            <button type="button" className="model-button" aria-label="Run settings" aria-expanded={settings} onClick={() => setSettings(!settings)}>
              <Icon name="sliders" size={15} /><span>{w.model}</span><Icon name="down" size={13} />
            </button>
            {settings && <section className="settings-popover" aria-label="Run settings">
              <header><strong>Run settings</strong><button type="button" className="icon-button" aria-label="Close run settings" onClick={() => setSettings(false)}><Icon name="x" size={15} /></button></header>
              <label>Model<select value={w.model} onChange={(event) => w.setModel(event.target.value)}>{models.map((model) => <option key={model}>{model}</option>)}</select></label>
              <label>Reasoning effort<select value={w.effort} onChange={(event) => w.setEffort(event.target.value)}><option>Low</option><option>Medium</option><option>High</option></select></label>
              <label>System prompt<textarea rows={2} value={w.systemPrompt} onChange={(event) => w.setSystemPrompt(event.target.value)} placeholder="Instructions for this run" /></label>
            </section>}
          </div>
          {running
            ? <button type="button" className="send-button" aria-label="Stop" title="Stop" onClick={w.stop}><Icon name="stop" size={18} /></button>
            : <button type="submit" className="send-button" aria-label="Send" title="Send" disabled={!w.draft.trim()}><Icon name="send" size={19} /></button>}
        </div>
      </form>
    </div>
  );
}

export function ArtifactPanel({ workspace: w, inline = false }: { workspace: Workspace; inline?: boolean }) {
  const version = w.artifact;
  const html = useMemo(() => version ? artifactDocument(version, w.theme) : "", [version, w.theme]);

  function download() {
    if (!version) return;
    const href = URL.createObjectURL(new Blob([html], { type: "text/html" }));
    const link = document.createElement("a");
    link.href = href;
    link.download = "regional-sales-v" + version.version + ".html";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(href), 1000);
  }

  return <section className={"artifact-panel" + (inline ? " inline-artifact" : "")} aria-label="Artifact preview" id={inline ? "inline-artifact" : undefined}>
    <header className="panel-header">
      <div className="panel-title"><span className="artifact-icon"><Icon name="chart" size={19} /></span><div><h2>{version?.title ?? "Artifacts"}</h2>{version && <small>Interactive HTML</small>}</div></div>
      <div className="panel-controls">
        {version && <label className="version-picker"><select aria-label="Artifact version" value={version.id} onChange={(event) => w.selectArtifact(event.target.value)}>
          {w.thread.artifacts.map((item) => <option key={item.id} value={item.id}>Version {item.version}</option>)}
        </select></label>}
        {!inline && <button type="button" className="icon-button panel-close" aria-label="Close artifact panel" onClick={() => w.setInspecting(false)}><Icon name="x" /></button>}
      </div>
    </header>
    {version ? <>
      <div className="panel-toolbar">
        <div className="segmented" role="group" aria-label="Artifact view">
          <button type="button" aria-pressed={w.previewMode === "preview"} onClick={() => w.setPreviewMode("preview")}>Preview</button>
          <button type="button" aria-pressed={w.previewMode === "source"} onClick={() => w.setPreviewMode("source")}>HTML source</button>
        </div>
        <div className="panel-controls"><button type="button" className="tool-button revise-button" onClick={w.editArtifact}>Revise</button><button type="button" className="icon-button" aria-label="Download HTML" title="Download HTML" onClick={download}><Icon name="download" /></button></div>
      </div>
      {w.previewMode === "preview"
        ? <iframe key={version.id} title={version.title + " preview"} sandbox="allow-scripts" srcDoc={html} />
        : <pre className="preview-source" aria-label="Artifact HTML source" tabIndex={0}><code>{html}</code></pre>}
    </> : <div className="panel-empty"><Icon name="chart" size={27} /><p>Generated artifacts appear here.</p></div>}
  </section>;
}

const stepInfo = [
  { label: "Model request", icon: "sparkle", duration: "0.41 s", detail: "582 input · 116 output tokens", cost: "$0.00012" },
  { label: "Python execution", icon: "code", duration: "0.23 s", detail: "CSV grouped by region", cost: null },
  { label: "HTML request", icon: "chart", duration: "1.18 s", detail: "903 input · 348 output tokens", cost: "$0.00052" },
] as const;

export function Inspector({ workspace: w }: { workspace: Workspace }) {
  const [selected, setSelected] = useState(1);
  const [output, setOutput] = useState<"json" | "python">("json");
  const available = w.run?.reusedResult ? stepInfo.slice(2) : w.run?.usedPython ? stepInfo : stepInfo.slice(0, 1);
  const index = Math.min(selected, available.length - 1);
  const step = available[index];
  const regions = w.thread.attachment?.regions ?? w.artifact?.regions ?? regionalSales;
  const dataText = JSON.stringify(Object.fromEntries(regions.map((region) => [region.name, region.amount])), null, 2);
  const python = [
    "import csv, json", "from collections import defaultdict", "", "totals = defaultdict(float)",
    'with open("/tmp/input.csv") as file:', "    for row in csv.DictReader(file):",
    '        totals[row["region"]] += float(row["amount"])', "", "print(json.dumps(totals))",
  ].join("\n");
  return (
    <section className="inspector" aria-label="Run inspector">
      <header className="panel-header">
        <div className="panel-title"><span className="artifact-icon"><Icon name="layers" size={19} /></span><div><h2>Run inspector</h2>{w.run && <small>{w.run.model ?? models[0]} · {w.run.effort ?? "Low"}</small>}</div></div>
        <button type="button" className="icon-button panel-close" aria-label="Close run inspector" onClick={() => w.setInspecting(false)}><Icon name="x" /></button>
      </header>
      {w.run ? <>
        <div className="run-totals">
          <div><small>Status</small><strong>{w.run.outcome[0].toUpperCase() + w.run.outcome.slice(1)}</strong></div>
          <div><small>Total time</small><strong>{w.run.reusedResult ? "1.18 s" : w.run.usedPython ? "1.82 s" : "0.64 s"}</strong></div>
          <div><small>Estimated cost</small><strong>{w.run.reusedResult ? "$0.00052" : w.run.usedPython ? "$0.00064" : "$0.00012"}</strong></div>
        </div>
        <ol className="inspector-steps" aria-label="Run steps">
          {available.map((item, i) => <li key={item.label}><button type="button" aria-pressed={index === i} onClick={() => setSelected(i)}>
            <span className="step-icon"><Icon name={item.icon} size={16} /></span><span>{item.label}</span><small>{item.duration}</small>
          </button></li>)}
        </ol>
        <div className="step-detail">
          <div className="step-detail-title"><strong>{step.label}</strong><span><Icon name={w.run.outcome === "failed" && step.label === "HTML request" ? "x" : "check"} size={15} />{w.run.outcome === "failed" && step.label === "HTML request" ? "Failed" : w.run.outcome === "running" ? "Running" : w.run.outcome === "cancelled" ? "Cancelled" : "Completed"}</span></div>
          <p>{step.detail}</p>
          {step.label === "Python execution" ? <>
            <div className="segmented" role="group" aria-label="Python details">
              <button type="button" aria-pressed={output === "json"} onClick={() => setOutput("json")}>Computed JSON</button>
              <button type="button" aria-pressed={output === "python"} onClick={() => setOutput("python")}>Python code</button>
            </div>
            <pre tabIndex={0} aria-label={output === "json" ? "Computed JSON" : "Python code"}><code>{output === "json" ? dataText : python}</code></pre>
          </> : step.cost && <div className="step-cost"><small>Estimated cost</small>{step.cost}</div>}
          {w.run.reusedResult && <details className="reused-result"><summary>Reused Python result</summary><pre tabIndex={0} aria-label="Reused Python result">{dataText}</pre></details>}
        </div>
        {w.run.artifactId && <button type="button" className="tool-button inspector-artifact" onClick={() => w.openArtifact(w.run?.artifactId)}><Icon name="chart" /> Open saved artifact <Icon name="open" size={14} /></button>}
      </> : <div className="panel-empty"><Icon name="layers" size={27} /><p>Run details appear after you send a message.</p></div>}
    </section>
  );
}
