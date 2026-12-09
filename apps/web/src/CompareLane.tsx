import { Fragment, useEffect, useRef } from "react";
import { ArtifactDownload, ArtifactPreview } from "./ArtifactPreview";
import { MessageActions } from "./MessageActions";
import { type AgentSettings, type Side, sideNames } from "./comparison";
import {
  effortLabels, indexRunHistory, latestFileVersions, providerLabel, type ArtifactVersion, type Conversation, type CsvFile, type ModelCatalog,
  type Message, type ModelRun, type ToolAction,
} from "./conversation";
import { ModelRunDetails, ModelRunMetrics } from "./ModelRunDetails";
import { ReplyMarkdown } from "./ReplyMarkdown";
import { RunActivity } from "./RunActivity";

export interface LaneState {
  id: string | null;
  messages: Message[];
  runs: ModelRun[];
  csv: CsvFile | null;
  reply: string;
  tool: ToolAction | null;
  stopping: boolean;
  error: string;
}

export function laneFrom(conversation?: Conversation): LaneState {
  return {
    id: conversation?.id ?? null,
    messages: conversation?.messages ?? [],
    runs: conversation?.model_runs ?? [],
    csv: conversation?.csv_file ?? null,
    reply: "", tool: null, stopping: false, error: "",
  };
}

export function activeRun(lane: LaneState): ModelRun | undefined {
  return lane.runs.find((run) => run.status === "running");
}

export function CompareLane({
  side, lane, settings, catalog, canEdit, canRetry, retrying, selectedVersion, onSettings, onStop, onRetry, onArtifact, onReuse,
  canRevise, onRevise, mcpServerName,
}: {
  side: Side;
  lane: LaneState;
  settings: AgentSettings | undefined;
  catalog: ModelCatalog | null;
  mcpServerName?: string;
  canEdit: boolean;
  canRetry: boolean;
  retrying: boolean;
  selectedVersion?: string;
  onSettings: () => void;
  onStop: () => void;
  onRetry: () => void;
  onArtifact: (artifact: ArtifactVersion) => void;
  onReuse: (content: string) => void;
  canRevise: boolean;
  onRevise: (artifact: ArtifactVersion) => void;
}) {
  const scroll = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const running = activeRun(lane);
  const latestRun = lane.runs.at(-1);
  const label = sideNames[side];
  const conversationId = lane.id;
  const runHistory = indexRunHistory(lane.runs);
  const latestFiles = latestFileVersions(lane.messages);

  useEffect(() => {
    if (scroll.current && follow.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [lane.messages, lane.reply, lane.runs, lane.tool]);

  return (
    <section className="compare-lane" data-side={side} aria-label={label}>
      <header className="compare-lane-header">
        <span className="compare-avatar" aria-hidden="true">{side === 0 ? "A" : "B"}</span>
        <div className="compare-agent-name">
          <h2>{label}</h2>
          {settings && <p>{settings.model || "Choose a model"}
            {settings.model && ` · ${providerLabel(settings.provider, catalog, latestRun?.settings?.provider_name)}`}
            {settings.reasoning_effort && ` · ${effortLabels[settings.reasoning_effort]} effort`}
          </p>}
          {mcpServerName && <p>MCP · {mcpServerName}</p>}
        </div>
        {running && <button type="button" className="compare-button" disabled={lane.stopping}
          onClick={onStop}>Stop {label}</button>}
        <button type="button" className="compare-button" aria-label={`${label} settings`}
          onClick={onSettings} disabled={!canEdit}>Settings</button>
      </header>
      <div ref={scroll} className="compare-transcript" tabIndex={0} aria-label={`${label} transcript`}
        onScroll={({ currentTarget }) => {
          follow.current = currentTarget.scrollHeight - currentTarget.scrollTop - currentTarget.clientHeight < 48;
        }}>
        <div className="compare-messages" role="log" aria-label={`${label} conversation`}>
          {lane.messages.map((message) => (
            <Fragment key={message.id}>
              <article className={`message ${message.role}`}>
                <div className="message-heading">
                  <strong className="message-author">{message.role === "user" ? "You" : label}</strong>
                  <MessageActions message={message} onReuse={onReuse} reuseDisabled={!settings} />
                </div>
                {message.role === "user" ? <p>{message.content}</p> : <ReplyMarkdown content={message.content} />}
              </article>
              {conversationId && message.artifacts.map((version) => version.filename ? (
                <ArtifactDownload key={version.id} artifact={version} conversationId={conversationId}
                  onRevise={latestFiles.get(version.artifact_id) === version.id ? () => onRevise(version) : undefined}
                  disabled={!canRevise} />
              ) : (
                <ArtifactPreview key={version.id} artifact={version} open={selectedVersion === version.id}
                  onOpen={() => onArtifact(version)} />
              ))}
              {runHistory.activity.get(message.id)?.map((run) => (
                <RunActivity key={run.id} run={run}
                  tool={run.id === running?.id ? lane.tool : null}
                  stopping={run.id === running?.id && lane.stopping}
                  hasReply={run.id === running?.id && Boolean(lane.reply)}
                  retry={run.status === "failed" && run.id === latestRun?.id ? {
                    label: `Retry ${label}`, disabled: !canRetry, onClick: onRetry,
                  } : undefined} />
              ))}
              {runHistory.details.get(message.id)?.map((run) => (
                <div key={run.id} className="compare-run">
                  {run.status !== "running" && <ModelRunMetrics run={run} />}
                  <ModelRunDetails run={run} conversationId={lane.id} artifacts={message.artifacts}
                    onOpenArtifact={onArtifact} />
                </div>
              ))}
            </Fragment>
          ))}
          {lane.reply && <article className="message assistant">
            <div className="message-heading"><strong className="message-author">{label}</strong></div>
            <ReplyMarkdown content={lane.reply} />
          </article>}
        </div>
        {retrying && !running && latestRun?.status === "failed" &&
          <p className="compare-lane-status" role="status">Starting retry…</p>}
        {lane.error && <p className="tool-error" role="alert">{lane.error}</p>}
      </div>
    </section>
  );
}
