import { Fragment, useEffect, useRef } from "react";
import { ArtifactPreview } from "./ArtifactPreview";
import { type AgentSettings, type Side, sideNames } from "./comparison";
import {
  effortLabels, providerLabels, toolProgress, type ArtifactVersion, type Conversation, type CsvFile,
  type Message, type ModelRun, type ToolAction,
} from "./conversation";
import { ModelRunDetails, ModelRunMetrics } from "./ModelRunDetails";
import { ReplyMarkdown } from "./ReplyMarkdown";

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
  side, lane, settings, canEdit, selectedVersion, onSettings, onStop, onArtifact,
}: {
  side: Side;
  lane: LaneState;
  settings: AgentSettings | undefined;
  canEdit: boolean;
  selectedVersion?: string;
  onSettings: () => void;
  onStop: () => void;
  onArtifact: (artifact: ArtifactVersion) => void;
}) {
  const scroll = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const running = activeRun(lane);
  const label = sideNames[side];
  const runsByMessage = new Map<number, ModelRun[]>();
  for (const run of lane.runs) {
    const messageId = run.assistant_message_id ?? run.user_message_id;
    const runs = runsByMessage.get(messageId) ?? [];
    runs.push(run);
    runsByMessage.set(messageId, runs);
  }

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
            {settings.model && ` · ${providerLabels[settings.provider]}`}
            {settings.reasoning_effort && ` · ${effortLabels[settings.reasoning_effort]} effort`}
          </p>}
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
                <strong className="message-author">{message.role === "user" ? "You" : label}</strong>
                {message.role === "user" ? <p>{message.content}</p> : <ReplyMarkdown content={message.content} />}
              </article>
              {message.artifacts.map((version) => (
                <ArtifactPreview key={version.id} artifact={version} open={selectedVersion === version.id}
                  onOpen={() => onArtifact(version)} />
              ))}
              {runsByMessage.get(message.id)?.map((run) => (
                <div key={run.id} className="compare-run">
                  {run.tool_error && <p className="tool-error" role="alert">{run.tool_error}</p>}
                  {run.status !== "running" && <ModelRunMetrics run={run} />}
                  <ModelRunDetails run={run} conversationId={lane.id} artifacts={message.artifacts}
                    onOpenArtifact={onArtifact} />
                </div>
              ))}
            </Fragment>
          ))}
          {lane.reply && <article className="message assistant">
            <strong className="message-author">{label}</strong>
            <ReplyMarkdown content={lane.reply} />
          </article>}
        </div>
        {running && <p className="compare-lane-status" role="status">
          {lane.stopping ? "Stopping reply…" : lane.tool ? toolProgress[lane.tool] : "Generating reply…"}
        </p>}
        {lane.error && <p className="tool-error" role="alert">{lane.error}</p>}
      </div>
    </section>
  );
}
