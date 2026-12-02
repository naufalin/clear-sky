import type { ModelRun } from "./conversation";

const statusLabels: Record<ModelRun["status"], string> = {
  running: "Running",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
  interrupted: "Interrupted",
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

export function ModelRunDetails({ run }: { run: ModelRun }) {
  const cost = run.cost;
  const usage = run.usage;
  return (
    <details className={`model-run model-run-${run.status}`}>
      <summary>{statusLabels[run.status]} · {run.model}</summary>
      <dl>
        <div><dt>Run ID</dt><dd>{run.id}</dd></div>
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
          <dd>
            {cost ? `${usd.format(Number(cost.usd))} (${cost.kind}${cost.partial ? ", partial" : ""})` : unavailable}
            {cost?.source && (
              <span className="rate-source">
                <a href={cost.source} target="_blank" rel="noreferrer">Rate source</a>
                {cost.rate_date && ` · ${cost.rate_date}`}
              </span>
            )}
          </dd>
        </div>
      </dl>
      {run.system_prompt && (
        <div className="run-instructions"><strong>Run instructions</strong><p>{run.system_prompt}</p></div>
      )}
    </details>
  );
}
