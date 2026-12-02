import { useEffect, useState } from "react";
import { loadRunAnalysis, type CsvAnalysisDetails } from "./conversation";

function SavedPythonDetails({ runId }: { runId: string }) {
  const [analysis, setAnalysis] = useState<CsvAnalysisDetails | null>();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const request = new AbortController();
    void loadRunAnalysis(runId, request.signal).then((saved) => {
      if (!request.signal.aborted) setAnalysis(saved);
    }).catch(() => {
      if (!request.signal.aborted) setFailed(true);
    });
    return () => request.abort();
  }, [runId, attempt]);

  if (failed) return (
    <div>
      <p role="alert">Could not load Python details.</p>
      <button type="button" onClick={() => {
        setFailed(false);
        setAttempt((value) => value + 1);
      }}>Retry</button>
    </div>
  );
  if (analysis === undefined) return <p role="status">Loading Python details…</p>;
  if (analysis === null) return <p>Python details unavailable for this run.</p>;

  return (
    <>
      <div>Python code</div>
      <pre tabIndex={0} aria-label="Python code"><code>{analysis.code}</code></pre>
      <div>Computed JSON</div>
      {analysis.result_json === null
        ? <p>Unavailable</p>
        : <pre tabIndex={0} aria-label="Computed JSON"><code>{analysis.result_json}</code></pre>}
    </>
  );
}

export function PythonRunDetails({ runId, reused = false }: { runId: string; reused?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="python-run-details" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>{reused ? "Reused Python result" : "Python details"}</summary>
      {open && <SavedPythonDetails runId={runId} />}
    </details>
  );
}
