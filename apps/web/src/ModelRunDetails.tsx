import { artifactVersionPath, providerLabel, runStatusLabels, type ArtifactVersion, type ModelRun, type RunStep } from "./conversation";
import { PythonRunDetails } from "./PythonRunDetails";

const stepLabels: Record<RunStep["kind"], string> = {
  mcp_tool: "MCP tool",
  mcp_summary_request: "Reply from MCP result",
  model_request: "Model request",
  python_execution: "Python execution",
  html_request: "HTML request",
  summary_request: "CSV summary",
  csv_generation: "CSV generation",
  xlsx_generation: "Excel generation",
  docx_generation: "Word generation",
  pdf_generation: "PDF rendering",
  pptx_generation: "PowerPoint generation",
};

const unavailable = "Unavailable";
const number = new Intl.NumberFormat();
const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 12,
});
const milliseconds = (value: number | null) => value === null ? unavailable : `${number.format(value)} ms`;
const tokens = (value: number | null | undefined, partial = false) =>
  value == null ? unavailable : `${number.format(value)}${partial ? " (partial)" : ""}`;
const costText = (cost: ModelRun["cost"]) =>
  cost ? `${usd.format(Number(cost.usd))} (${cost.kind}${cost.partial ? ", partial" : ""})` : unavailable;

function CostDetails({ cost }: { cost: ModelRun["cost"] }) {
  return (
    <>
      {costText(cost)}
      {cost?.source && (
        <span className="rate-source">
          <a href={cost.source} target="_blank" rel="noreferrer">Rate source</a>
          {cost.rate_date && ` · ${cost.rate_date}`}
        </span>
      )}
    </>
  );
}

export function ModelRunMetrics({ run }: { run: ModelRun }) {
  return (
    <dl className="compare-metrics">
      <div><dt>First text</dt><dd>{milliseconds(run.first_text_ms)}</dd></div>
      <div><dt>Total</dt><dd>{milliseconds(run.total_latency_ms)}</dd></div>
      <div><dt>Cost</dt><dd>{costText(run.cost)}</dd></div>
    </dl>
  );
}

export function ModelRunDetails({ run, conversationId, artifacts, onOpenArtifact }: {
  run: ModelRun;
  conversationId: string | null;
  artifacts: ArtifactVersion[];
  onOpenArtifact: (artifact: ArtifactVersion) => void;
}) {
  const cost = run.cost;
  const usage = run.usage;
  return (
    <details className={`model-run model-run-${run.status}`}>
      <summary>{runStatusLabels[run.status]} · {run.model}</summary>
      {run.steps && run.steps.length > 0 && (
        <div className="run-steps">
          <strong>Steps</strong>
          <ol aria-label="Run steps" role="list">
            {run.steps.map((step, index) => (
              <li key={index} data-status={step.status}>
                <div className="run-step-heading">
                  <strong>{stepLabels[step.kind]}</strong>
                  <span>{runStatusLabels[step.status]}{step.status !== "running" && ` · ${milliseconds(step.duration_ms)}`}</span>
                </div>
                {(step.kind === "model_request" || step.kind === "html_request" || step.kind === "summary_request") && (
                  <dl>
                    <div><dt>Input tokens</dt><dd>{tokens(step.usage?.input_tokens, step.usage?.partial)}</dd></div>
                    <div><dt>Output tokens</dt><dd>{tokens(step.usage?.output_tokens, step.usage?.partial)}</dd></div>
                    <div><dt>Cost</dt><dd><CostDetails cost={step.cost} /></dd></div>
                  </dl>
                )}
                {step.kind === "python_execution" && run.status !== "running" && <PythonRunDetails runId={run.id} />}
              </li>
            ))}
          </ol>
        </div>
      )}
      {typeof run.settings?.csv_result_run_id === "string" && (
        <PythonRunDetails runId={run.id} reused />
      )}
      {conversationId && artifacts.length > 0 && (
        <div className="run-artifacts">
          {artifacts.map((artifact) => artifact.filename ? (
            <a key={artifact.id} download href={`${artifactVersionPath(conversationId, artifact.id)}/download`}>
              Download {artifact.filename}
            </a>
          ) : (
            <a
              key={artifact.id}
              href={`${artifactVersionPath(conversationId, artifact.id)}/preview`}
              onClick={(event) => {
                if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                event.preventDefault();
                onOpenArtifact(artifact);
              }}
            >
              Open {artifact.title} · Version {artifact.version}
            </a>
          ))}
        </div>
      )}
      <dl>
        <div><dt>Run ID</dt><dd>{run.id}</dd></div>
        <div><dt>Provider</dt><dd>{run.provider ? providerLabel(run.provider, null, run.settings?.provider_name) : unavailable}</dd></div>
        <div><dt>Resolved model</dt><dd>{run.resolved_model ?? unavailable}</dd></div>
        <div><dt>Run reasoning effort</dt><dd>{run.settings?.reasoning_effort ?? "Model default"}</dd></div>
        {run.settings?.max_output_tokens !== undefined && (
          <div><dt>Output limit</dt><dd>{run.settings.max_output_tokens}</dd></div>
        )}
        {run.settings?.service_tier && <div><dt>Requested service tier</dt><dd>{run.settings.service_tier}</dd></div>}
        <div><dt>Time to first text</dt><dd>{milliseconds(run.first_text_ms)}</dd></div>
        <div><dt>Total latency</dt><dd>{milliseconds(run.total_latency_ms)}</dd></div>
        <div><dt>Input tokens</dt><dd>{tokens(usage?.input_tokens, usage?.partial)}</dd></div>
        <div><dt>Cached input tokens</dt><dd>{tokens(usage?.cached_input_tokens, usage?.partial)}</dd></div>
        <div><dt>Output tokens</dt><dd>{tokens(usage?.output_tokens, usage?.partial)}</dd></div>
        <div><dt>Total tokens</dt><dd>{tokens(usage?.total_tokens, usage?.partial)}</dd></div>
        <div>
          <dt>Cost</dt>
          <dd><CostDetails cost={cost} /></dd>
        </div>
      </dl>
      {run.system_prompt && (
        <div className="run-instructions"><strong>Run instructions</strong><p>{run.system_prompt}</p></div>
      )}
    </details>
  );
}
