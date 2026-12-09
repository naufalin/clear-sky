import { useId, useState } from "react";
import Markdown from "react-markdown";
import { runStatusLabels, toolProgress, type ModelRun, type RunStep, type ToolAction } from "./conversation";
import { WorkspaceIcon } from "./WorkspaceIcon";
import "./run-activity.css";

const stepActions: Partial<Record<RunStep["kind"], ToolAction>> = {
  python_execution: "analyze_csv",
  html_request: "create",
  summary_request: "summarize_csv",
  csv_generation: "generate_csv",
  xlsx_generation: "generate_xlsx",
  docx_generation: "generate_docx",
  pdf_generation: "generate_pdf",
  pptx_generation: "generate_pptx",
};

const actionLabels: Record<ToolAction, string> = {
  analyze_csv: "Run Python on CSV",
  summarize_csv: "Summarize CSV results",
  generate_csv: "Generate CSV file",
  generate_xlsx: "Generate Excel workbook",
  generate_docx: "Generate Word document",
  generate_pdf: "Render PDF report",
  generate_pptx: "Generate PowerPoint slides",
  create: "Create HTML artifact",
  revise: "Revise HTML artifact",
};

const timeFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const summaryElements = ["p", "strong", "em", "code", "ul", "ol", "li"];

function duration(ms: number) {
  return ms < 1000 ? `${timeFormat.format(ms)} ms` : `${timeFormat.format(ms / 1000)} s`;
}

function stepLabel(step: RunStep, hasReply: boolean, revising: boolean) {
  if (step.kind === "mcp_tool") return [step.mcp_server, step.mcp_tool].filter(Boolean).join(" · ") || "MCP tool";
  if (step.kind === "mcp_summary_request") return step.status === "running" ? "Writing reply from MCP result…" : "Reply from MCP result";
  if (revising && step.kind === "csv_generation") return step.status === "running" ? "Revising CSV file…" : "Revise CSV file";
  if (revising && step.kind === "xlsx_generation") return step.status === "running" ? "Revising Excel workbook…" : "Revise Excel workbook";
  const action = step.artifact_action ?? stepActions[step.kind];
  if (action) return step.status === "running" ? toolProgress[action] : actionLabels[action];
  if (step.status !== "running") return "Model request";
  return hasReply ? "Writing reply…" : "Waiting for model…";
}

interface RetryAction {
  label: string;
  disabled: boolean;
  onClick: () => void;
}

export function RunActivity({ run, tool, stopping, hasReply = false, retry }: {
  run: ModelRun;
  tool?: ToolAction | null;
  stopping?: boolean;
  hasReply?: boolean;
  retry?: RetryAction;
}) {
  const panelId = useId();
  const [manualOpen, setManualOpen] = useState<boolean | null>(null);
  const steps = run.steps ?? [];
  const running = run.status === "running";
  const open = manualOpen ?? (running || run.status === "failed" || run.status === "interrupted");
  const lastStep = steps.at(-1);
  const endedAtStep = lastStep?.status === "failed" || lastStep?.status === "interrupted";
  const error = run.status === "failed"
    ? run.provider_error ?? run.tool_error ?? "The model did not complete the reply."
    : null;
  const notice = error && (
    <div className="run-activity-error">
      <p className="tool-error" role="alert">{error}</p>
      {retry && <button type="button" className="run-activity-retry" disabled={retry.disabled}
        onClick={retry.onClick}>{retry.label}</button>}
    </div>
  );
  const lastAction = lastStep && (lastStep.artifact_action ?? stepActions[lastStep.kind]);
  const currentStatus = stopping ? "Stopping reply…"
    : tool && tool !== lastAction ? toolProgress[tool]
      : lastStep?.status === "running" ? null
        : steps.length ? "Finishing reply…" : "Waiting for model…";

  if (!steps.length && run.status === "completed") return null;
  return (
    <section className="run-activity" aria-label="Run activity" data-status={run.status}>
      <button type="button" className="run-activity-toggle" aria-expanded={open} aria-controls={panelId}
        onClick={() => setManualOpen(!open)}>
        <WorkspaceIcon name="chevron" />
        <strong>Activity</strong>
        <span>{runStatusLabels[run.status]}</span>
        {steps.length > 0 && <span>{steps.length} {steps.length === 1 ? "step" : "steps"}</span>}
        {run.total_latency_ms !== null && <span>{duration(run.total_latency_ms)}</span>}
      </button>
      <div id={panelId} hidden={!open} className="run-activity-panel">
        {steps.length > 0 && (
          <ol aria-label="Activity steps" role="list">
            {steps.map((step, index) => (
              <li key={index} data-status={step.status}>
                <div className="run-activity-row">
                  <span>{stepLabel(step, hasReply, typeof run.settings?.revision_source_version_id === "string")}</span>
                  <span>{runStatusLabels[step.status]}
                    {step.duration_ms !== null && ` · ${duration(step.duration_ms)}`}
                  </span>
                </div>
                {step.reasoning_summary && (
                  <div className="run-reasoning-summary" aria-live="off">
                    <strong>Reasoning summary</strong>
                    <Markdown skipHtml allowedElements={summaryElements} unwrapDisallowed>
                      {step.reasoning_summary}
                    </Markdown>
                  </div>
                )}
                {index === steps.length - 1 && endedAtStep && notice}
              </li>
            ))}
          </ol>
        )}
        {running && currentStatus && <p className="run-activity-note" role="status">{currentStatus}</p>}
        {!running && !steps.length && !error && <p className="run-activity-note">No steps were recorded.</p>}
        {!endedAtStep && notice}
      </div>
    </section>
  );
}
