import { artifactVersionPath, type ArtifactVersion } from "./conversation";
import { WorkspaceIcon } from "./WorkspaceIcon";

const fileFormatLabels: Record<string, string> = { csv: "CSV", xlsx: "Excel", docx: "Word", pdf: "PDF", pptx: "PowerPoint" };

export function ArtifactDownload({ artifact, conversationId, onRevise, disabled }: {
  artifact: ArtifactVersion;
  conversationId: string;
  onRevise?: () => void;
  disabled?: boolean;
}) {
  const suffix = artifact.filename?.split(".").at(-1)?.toLowerCase() ?? "";
  const format = fileFormatLabels[suffix] ?? "file";
  return (
    <section className="artifact" aria-label={`${artifact.title} version ${artifact.version}`}>
      <div className="artifact-header">
        <a className="artifact-open artifact-download" download
          href={`${artifactVersionPath(conversationId, artifact.id)}/download`}
          aria-label={`Download ${artifact.filename}`}>
          <span className="artifact-mark"><WorkspaceIcon name="download" /></span>
          <span className="artifact-card-title">
            <strong>{artifact.filename}</strong>
            <small>Download {format} · Version {artifact.version}</small>
          </span>
        </a>
        {onRevise && <button type="button" aria-label={`Revise ${artifact.title}`} onClick={onRevise} disabled={disabled}>Revise</button>}
      </div>
    </section>
  );
}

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
