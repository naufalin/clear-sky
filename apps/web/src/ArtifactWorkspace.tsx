import { apiFetch } from "./auth";
import { useEffect, useRef, useState } from "react";
import { artifactVersionPath, type ArtifactVersion } from "./conversation";
import { WorkspaceIcon } from "./WorkspaceIcon";

export type ArtifactView = "preview" | "source";
export const NARROW_ARTIFACT_LAYOUT = "(max-width: 60rem)";

function downloadName(version: ArtifactVersion): string {
  const title = version.title.normalize("NFKD").replace(/\p{Diacritic}/gu, "")
    .toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 72).replace(/^-+|-+$/g, "");
  return `${title || "artifact"}-v${version.version}.html`;
}

function ArtifactSource({ path }: { path: string }) {
  const [source, setSource] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const request = new AbortController();
    void apiFetch(path, { signal: request.signal }).then(async (response) => {
      if (!response.ok) throw new Error("Could not load HTML source.");
      const html = await response.text();
      if (!request.signal.aborted) setSource(html);
    }).catch(() => {
      if (!request.signal.aborted) setFailed(true);
    });
    return () => request.abort();
  }, [path, retry]);

  if (failed) return (
    <div className="artifact-source-status">
      <p role="alert">Could not load HTML source.</p>
      <button type="button" onClick={() => {
        setFailed(false);
        setRetry((value) => value + 1);
      }}>Retry</button>
    </div>
  );
  if (source === null) return <p className="artifact-source-status" role="status">Loading HTML source…</p>;
  return <pre className="artifact-source" tabIndex={0} aria-label="Artifact HTML source"><code>{source}</code></pre>;
}

export function ArtifactWorkspace({
  conversationId, versions, selected, view, onSelect, onView, onClose, onRevise, disabled,
}: {
  conversationId: string;
  versions: ArtifactVersion[];
  selected: ArtifactVersion;
  view: ArtifactView;
  onSelect: (version: ArtifactVersion) => void;
  onView: (view: ArtifactView) => void;
  onClose: () => void;
  onRevise?: (version: ArtifactVersion) => void;
  disabled?: boolean;
}) {
  const closeButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (window.matchMedia(NARROW_ARTIFACT_LAYOUT).matches) closeButton.current?.focus();
  }, []);

  const groups = new Map<string, ArtifactVersion[]>();
  for (const version of versions) {
    const group = groups.get(version.artifact_id) ?? [];
    group.push(version);
    groups.set(version.artifact_id, group);
  }
  for (const group of groups.values()) group.sort((first, second) => second.version - first.version);
  const currentVersions = groups.get(selected.artifact_id) ?? [];
  const path = artifactVersionPath(conversationId, selected.id);
  const sourcePath = `${path}/source`;

  return (
    <section className="artifact-workspace" id="artifact-workspace" aria-label="Artifact workspace">
      <header className="artifact-workspace-header">
        <div className="artifact-workspace-title">
          <span className="artifact-mark"><WorkspaceIcon name="chart" /></span>
          <div><h2>{selected.title}</h2><span>Interactive HTML</span></div>
        </div>
        <button ref={closeButton} type="button" className="icon-button"
          aria-label="Close artifact workspace" title="Close artifact workspace" onClick={onClose}>
          <WorkspaceIcon name="close" />
        </button>
      </header>
      <div className="artifact-pickers">
        <label>
          Artifact
          <select value={selected.artifact_id} onChange={(event) => {
            const latest = groups.get(event.target.value)?.[0];
            if (latest) onSelect(latest);
          }}>
            {[...groups.entries()].map(([id, group]) => (
              <option key={id} value={id}>{group[0].title}</option>
            ))}
          </select>
        </label>
        <label>
          Version
          <select value={selected.id} onChange={(event) => {
            const version = currentVersions.find((item) => item.id === event.target.value);
            if (version) onSelect(version);
          }}>
            {currentVersions.map((version, index) => (
              <option key={version.id} value={version.id}>
                Version {version.version}{index === 0 ? " (latest)" : ""}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="artifact-workspace-tools">
        <div className="artifact-view" role="group" aria-label="Artifact view">
          <button type="button" aria-pressed={view === "preview"} onClick={() => onView("preview")}>Preview</button>
          <button type="button" aria-pressed={view === "source"} onClick={() => onView("source")}>HTML source</button>
        </div>
        <div className="artifact-workspace-actions">
          {onRevise && <button type="button" disabled={disabled} onClick={() => onRevise(selected)}>Revise latest</button>}
          <a href={sourcePath} download={downloadName(selected)}>Download HTML</a>
        </div>
      </div>
      {view === "preview" ? (
        <iframe
          key={selected.id}
          className="artifact-frame"
          title={selected.title}
          src={`${path}/preview`}
          sandbox="allow-scripts"
          referrerPolicy="no-referrer"
        />
      ) : (
        <ArtifactSource key={selected.id} path={sourcePath} />
      )}
    </section>
  );
}
