import { apiFetch } from "./auth";
export interface ArtifactVersion {
  id: string;
  artifact_id: string;
  version: number;
  title: string;
  filename?: string | null;
}

export interface Message {
  id: number;
  role: "user" | "assistant";
  content: string;
  artifacts: ArtifactVersion[];
}

export function latestFileVersions(messages: Message[]) {
  const latest = new Map<string, string>();
  for (const { artifacts } of messages) {
    for (const artifact of artifacts) {
      if (/\.(csv|xlsx)$/i.test(artifact.filename ?? "")) latest.set(artifact.artifact_id, artifact.id);
    }
  }
  return latest;
}

export interface CatalogModel {
  id: string;
  name: string;
  supports_tools: boolean | null;
  supports_reasoning: boolean | null;
  supports_responses: boolean | null;
}

export interface CatalogGroup {
  provider_id: ProviderId;
  provider: string;
  selectable: boolean;
  tools_enabled: boolean;
  status: "ready" | "stale" | "unavailable";
  models: CatalogModel[];
}

export interface ModelCatalog {
  provider_id: ProviderId;
  provider: string;
  models: string[];
  reasoning: Record<string, { efforts: ReasoningEffort[]; default: ReasoningEffort | null }>;
  groups: CatalogGroup[];
}

export type ProviderId = "deterministic" | "openai" | "openrouter" | "subq" | `custom-${string}`;

const providerLabels: Partial<Record<ProviderId, string>> = {
  deterministic: "Deterministic provider", openai: "OpenAI", openrouter: "OpenRouter", subq: "SubQ",
};

export function providerLabel(id: ProviderId, catalog?: ModelCatalog | null, savedName?: unknown) {
  return catalog?.groups.find((group) => group.provider_id === id)?.provider
    || (typeof savedName === "string" ? savedName : undefined)
    || providerLabels[id] || "Custom provider";
}

export interface ModelSelection {
  provider: ProviderId;
  model: string;
}

export function modelSelectionFor(catalog: ModelCatalog, run?: ModelRun, slot = 0): ModelSelection {
  if (run?.provider) return { provider: run.provider, model: run.model };
  const model = run && catalog.models.includes(run.model)
    ? run.model : (catalog.models[slot] ?? catalog.models[0] ?? "");
  return { provider: catalog.provider_id, model };
}

export function selectableModelGroup(catalog: ModelCatalog | null, selection: ModelSelection | null) {
  return catalog?.groups.find((group) => group.selectable && group.provider_id === selection?.provider
    && group.models.some((model) => model.id === selection.model));
}

export function modelCanUseTools(catalog: ModelCatalog | null, selection: ModelSelection | null) {
  const group = selectableModelGroup(catalog, selection);
  return group?.tools_enabled === true && group.models.some(
    (model) => model.id === selection?.model && model.supports_tools === true,
  );
}

export function modelCanUseMcp(catalog: ModelCatalog | null, selection: ModelSelection | null) {
  return selection?.provider !== "deterministic" && modelCanUseTools(catalog, selection);
}

export function reasoningFor(catalog: ModelCatalog | null, selection: ModelSelection | null) {
  return catalog && selection && catalog.provider_id === selection.provider
    ? catalog.reasoning[selection.model] : undefined;
}

export type ReasoningEffort = "none" | "low" | "medium" | "high" | "xhigh" | "max";
export type ToolAction = "create" | "revise" | "analyze_csv" | "summarize_csv" | "generate_csv" | "generate_xlsx" | "generate_docx" | "generate_pdf" | "generate_pptx";

export const effortLabels: Record<ReasoningEffort, string> = {
  none: "None", low: "Low", medium: "Medium", high: "High", xhigh: "Extra high", max: "Maximum",
};
export const toolProgress: Record<ToolAction, string> = {
  create: "Creating HTML artifact…", revise: "Revising HTML artifact…", analyze_csv: "Analyzing CSV…",
  summarize_csv: "Summarizing CSV results…",
  generate_csv: "Generating CSV file…",
  generate_xlsx: "Generating Excel workbook…",
  generate_docx: "Generating Word document…",
  generate_pdf: "Rendering PDF report…",
  generate_pptx: "Generating PowerPoint slides…",
};

export interface CsvFile {
  filename: string;
  size_bytes: number;
}

export interface CsvAttachment {
  filename: string;
  content: string;
}

export interface CsvAnalysisDetails {
  code: string;
  result_json: string | null;
}

interface Usage {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cached_input_tokens: number | null;
  partial?: boolean;
}

interface Cost {
  usd: string;
  kind: "reported" | "estimated";
  source: string | null;
  rate_date: string | null;
  partial?: boolean;
}

type RunOutcome = "completed" | "failed" | "cancelled" | "interrupted";

export interface RunStep {
  kind: "model_request" | "python_execution" | "html_request" | "summary_request" | "csv_generation" | "xlsx_generation" | "docx_generation" | "pdf_generation" | "pptx_generation" | "mcp_tool" | "mcp_summary_request";
  status: "running" | RunOutcome;
  duration_ms: number | null;
  artifact_action?: "create" | "revise" | null;
  reasoning_summary?: string | null;
  mcp_server?: string | null;
  mcp_tool?: string | null;
  usage: Usage | null;
  cost: Cost | null;
}

export interface ModelRun {
  id: string;
  model: string;
  provider: ProviderId | null;
  status: "running" | RunOutcome;
  user_message_id: number;
  assistant_message_id: number | null;
  comparison_turn_id?: string | null;
  system_prompt: string | null;
  settings: Record<string, string | number | boolean> | null;
  resolved_model: string | null;
  first_text_ms: number | null;
  total_latency_ms: number | null;
  usage: Usage | null;
  cost: Cost | null;
  tool_error: string | null;
  provider_error?: string | null;
  steps?: RunStep[];
}

export const runStatusLabels: Record<ModelRun["status"], string> = {
  running: "Running",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
  interrupted: "Interrupted",
};

export function indexRunHistory(runs: ModelRun[]) {
  const activity = new Map<number, ModelRun[]>();
  const details = new Map<number, ModelRun[]>();
  for (const run of runs) {
    const turn = activity.get(run.user_message_id) ?? [];
    turn.push(run);
    activity.set(run.user_message_id, turn);
    const messageId = run.assistant_message_id ?? run.user_message_id;
    const records = details.get(messageId) ?? [];
    records.push(run);
    details.set(messageId, records);
  }
  return { activity, details };
}

export interface ConversationSummary {
  id: string;
  title: string;
  updated_at: string;
}

export interface Conversation extends ConversationSummary {
  messages: Message[];
  model_runs: ModelRun[];
  csv_file: CsvFile | null;
}

export function conversationUrl(id: string): string {
  return `/?${new URLSearchParams({ conversation: id })}`;
}

export function artifactVersionPath(conversationId: string, versionId: string): string {
  return `/api/conversations/${encodeURIComponent(conversationId)}/artifact-versions/${encodeURIComponent(versionId)}`;
}

export async function listConversations(
  query: string, limit: number, offset: number, signal: AbortSignal,
): Promise<ConversationSummary[]> {
  const search = new URLSearchParams({ q: query, limit: String(limit), offset: String(offset) });
  const response = await apiFetch(`/api/conversations?${search}`, { signal });
  if (!response.ok) throw new Error("Could not load conversation history.");
  return response.json() as Promise<ConversationSummary[]>;
}

export async function renameConversation(id: string, title: string): Promise<void> {
  const response = await apiFetch(`/api/conversations/${encodeURIComponent(id)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
  });
  if (!response.ok) throw new Error("Could not save the conversation title.");
}

interface SendMessage extends ModelSelection {
  conversation_id: string | null;
  content: string;
  system_prompt: string | null;
  revision_artifact_id?: string;
  reasoning_effort?: ReasoningEffort;
  csv_attachment?: CsvAttachment;
  mcp_server_id?: string;
}

type RunFinishedEvent = { type: RunOutcome; run_id: string; run: ModelRun; message: Message | null };
type RunActivityUpdate =
  | { type: "run_steps"; run_id: string; steps: RunStep[] }
  | { type: "reasoning_summary"; run_id: string; step_index: number; text: string };

export type ReplyEvent =
  | { type: "start"; run_id: string; conversation_id: string; message: Message; run: ModelRun; csv_file: CsvFile | null }
  | { type: "delta"; run_id: string; text: string }
  | { type: "tool_started"; run_id: string; action: ToolAction }
  | RunActivityUpdate
  | RunFinishedEvent;

export function updateRunActivity(runs: ModelRun[], update: RunActivityUpdate): ModelRun[] {
  return runs.map((run) => {
    if (run.id !== update.run_id) return run;
    const steps = update.type === "run_steps" ? update.steps
      : run.steps?.map((step, index) => index === update.step_index
        ? { ...step, reasoning_summary: update.text } : step);
    return { ...run, steps };
  });
}

export function isRunFinished(event: ReplyEvent): event is RunFinishedEvent {
  return event.type !== "start" && "run" in event;
}

export async function loadModels(signal: AbortSignal): Promise<ModelCatalog> {
  const response = await apiFetch("/api/models", { signal });
  if (!response.ok) throw new Error("Could not load the configured models.");
  return response.json() as Promise<ModelCatalog>;
}

export async function loadConversation(id: string, signal?: AbortSignal): Promise<Conversation> {
  const response = await apiFetch(`/api/conversations/${encodeURIComponent(id)}`, { signal });
  if (!response.ok) {
    throw new Error(response.status === 404 ? "Conversation not found." : "Could not open the conversation.");
  }
  return response.json() as Promise<Conversation>;
}

export async function loadRunAnalysis(runId: string, signal: AbortSignal): Promise<CsvAnalysisDetails | null> {
  const response = await apiFetch(`/api/model-runs/${encodeURIComponent(runId)}`, { signal });
  if (!response.ok) throw new Error("Could not load Python details.");
  const run = await response.json() as { csv_analysis?: CsvAnalysisDetails | null };
  return run.csv_analysis ?? null;
}

export async function stopRun(id: string): Promise<void> {
  const response = await apiFetch(`/api/model-runs/${encodeURIComponent(id)}/cancel`, { method: "POST" });
  if (!response.ok) throw new Error("Could not stop the model run.");
}

export function streamReply(message: SendMessage): AsyncGenerator<ReplyEvent> {
  return streamEvents<ReplyEvent>("/api/conversations/stream", message);
}

interface RetryOptions extends ModelSelection {
  reasoning_effort?: ReasoningEffort;
}

export function retryReply(id: string, options?: RetryOptions): AsyncGenerator<ReplyEvent> {
  return streamEvents<ReplyEvent>(`/api/model-runs/${encodeURIComponent(id)}/retry`, options ?? {});
}

export async function* streamEvents<Event>(path: string, body: object): AsyncGenerator<Event> {
  const response = await apiFetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    const detail = body?.detail;
    if (Array.isArray(detail)) {
      const fileError = detail.find((item) => Array.isArray(item?.loc) && item.loc.includes("csv_attachment"));
      if (typeof fileError?.msg === "string") throw new Error(fileError.msg.replace(/^Value error, /, ""));
    }
    throw new Error(typeof detail === "string" ? detail : "Could not send the message.");
  }
  if (!response.body) throw new Error("Could not open the reply stream.");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffered = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffered += decoder.decode(value, { stream: true });
      const frames = buffered.split("\n\n");
      buffered = frames.pop() ?? "";
      for (const frame of frames) {
        if (frame.startsWith("data: ")) {
          yield JSON.parse(frame.slice(6)) as Event;
        }
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
