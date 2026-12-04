import type { ArtifactVersion } from "./conversation";
import { WorkspaceIcon } from "./WorkspaceIcon";

export function ArtifactPreview({ artifact, open, onOpen, onRevise, disabled }: {
  artifact: ArtifactVersion;
  open: boolean;
  onOpen: () => void;
  onRevise?: () => void;
  disabled?: boolean;
}) {
  return (
    <section className="artifact" aria-label={`${artifact.title} version ${artifact.version}`}>
      <div className="artifact-header">
        <button
          className="artifact-open"
          type="button"
          aria-expanded={open}
          aria-controls={open ? "artifact-workspace" : undefined}
          aria-label={`Open ${artifact.title} preview`}
          onClick={onOpen}
        >
          <span className="artifact-mark"><WorkspaceIcon name="chart" /></span>
          <span className="artifact-card-title">
            <strong>{artifact.title}</strong>
            <small>HTML saved · Version {artifact.version}</small>
          </span>
        </button>
        {onRevise && <button
          type="button"
          aria-label={`Revise ${artifact.title}`}
          onClick={onRevise}
          disabled={disabled}
        >
          Revise
        </button>}
      </div>
    </section>
  );
}
