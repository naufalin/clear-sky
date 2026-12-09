import { apiFetch } from "./auth";
import { streamEvents, type Conversation, type CsvAttachment, type ModelSelection, type ReplyEvent, type ReasoningEffort } from "./conversation";

export type Side = 0 | 1;
export const sides: readonly Side[] = [0, 1];
export const sideNames = ["Agent A", "Agent B"] as const;
export type Pair<T> = [T, T];

export interface ComparisonSummary {
  id: string;
  title: string;
  updated_at: string;
}

export interface Comparison extends ComparisonSummary {
  lanes: Pair<Conversation>;
}

export interface AgentSettings extends ModelSelection {
  system_prompt: string | null;
  reasoning_effort?: ReasoningEffort;
  mcp_server_id?: string;
}

type ComparisonEvent =
  | { type: "comparison"; comparison: ComparisonSummary }
  | { type: "lane"; lane: Side; event: ReplyEvent }
  | { type: "lane_error"; lane: Side };

export function comparisonUrl(id: string): string {
  return `/compare?${new URLSearchParams({ comparison: id })}`;
}

export async function listComparisons(signal: AbortSignal): Promise<ComparisonSummary[]> {
  const response = await apiFetch("/api/comparisons", { signal });
  if (!response.ok) throw new Error("Could not load saved comparisons.");
  return response.json() as Promise<ComparisonSummary[]>;
}

export async function loadComparison(id: string, signal?: AbortSignal): Promise<Comparison> {
  const response = await apiFetch(`/api/comparisons/${encodeURIComponent(id)}`, { signal });
  if (!response.ok) {
    throw new Error(response.status === 404 ? "Comparison not found." : "Could not open the comparison.");
  }
  return response.json() as Promise<Comparison>;
}

export function streamComparison(body: {
  comparison_id: string | null;
  content: string;
  agents: Pair<AgentSettings & { revision_artifact_id?: string }>;
  csv_attachment?: CsvAttachment;
}): AsyncGenerator<ComparisonEvent> {
  return streamEvents<ComparisonEvent>("/api/comparisons/stream", body);
}
