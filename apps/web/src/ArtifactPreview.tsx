import { useState } from "react";

import type { ArtifactVersion } from "./conversation";

export function ArtifactPreview({ conversationId, artifact, onRevise, disabled }: {
  conversationId: string;
  artifact: ArtifactVersion;
  onRevise: () => void;
  disabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  const path = `/api/conversations/${encodeURIComponent(conversationId)}/artifact-versions/${encodeURIComponent(artifact.id)}/preview`;

  return (
    <section className="artifact" aria-label={`${artifact.title} version ${artifact.version}`}>
      <div className="artifact-header">
        <div>
          <h3>{artifact.title}</h3>
          <span>HTML · Version {artifact.version}</span>
        </div>
        <div className="artifact-actions">
          <button
            type="button"
            aria-expanded={open}
            aria-label={`${open ? "Close" : "Open"} ${artifact.title} preview`}
            onClick={() => setOpen(!open)}
          >
            {open ? "Close preview" : "Open preview"}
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
      {open && (
        <iframe className="artifact-frame" title={artifact.title} src={path}
          sandbox="allow-scripts" referrerPolicy="no-referrer"
        />
      )}
    </section>
  );
}
