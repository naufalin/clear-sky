import type { ArtifactVersion } from "./conversation";

export function ArtifactPreview({ artifact, open, onOpen, onRevise, disabled }: {
  artifact: ArtifactVersion;
  open: boolean;
  onOpen: () => void;
  onRevise: () => void;
  disabled: boolean;
}) {
  return (
    <section className="artifact" aria-label={`${artifact.title} version ${artifact.version}`}>
      <div className="artifact-header">
        <div>
          <h3>{artifact.title}</h3>
          <span>HTML saved · Version {artifact.version}</span>
        </div>
        <div className="artifact-actions">
          <button
            type="button"
            aria-expanded={open}
            aria-controls={open ? "artifact-workspace" : undefined}
            aria-label={`Open ${artifact.title} preview`}
            onClick={onOpen}
          >
            Open preview
          </button>
          <button
            type="button"
            aria-label={`Revise ${artifact.title}`}
            onClick={onRevise}
            disabled={disabled}
          >
            Revise
          </button>
        </div>
      </div>
    </section>
  );
}
