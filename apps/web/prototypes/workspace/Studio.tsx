import { ArtifactPanel, Composer, History, Icon, Inspector, Transcript, WorkspaceTitle, useWorkspace } from "./shared";

export function Studio() {
  const workspace = useWorkspace("studio");
  return (
    <div className="workspace-shell studio" data-inspecting={workspace.inspecting} data-history-open={workspace.historyOpen}>
      {workspace.historyOpen && <button className="overlay-shade mobile-shade" type="button" aria-label="Dismiss conversations" onClick={() => workspace.setHistoryOpen(false)} />}
      <aside className="history-slot">
        <History workspace={workspace} onClose={() => workspace.setHistoryOpen(false)}>
          <footer className="history-footer"><span className="local-dot" />Local workspace</footer>
        </History>
      </aside>
      <main className="main-workspace">
        <WorkspaceTitle workspace={workspace}>
          <button type="button" className="tool-button workspace-artifact-trigger" aria-expanded={workspace.inspecting && workspace.panel === "artifact"} onClick={() => {
            if (workspace.inspecting && workspace.panel === "artifact") workspace.setInspecting(false);
            else workspace.openArtifact();
          }}><Icon name="chart" size={17} /><span>Artifacts</span></button>
        </WorkspaceTitle>
        <div className="transcript-scroll"><Transcript workspace={workspace} /></div>
        <Composer workspace={workspace} />
      </main>
      {workspace.inspecting && <aside className="context-slot">
        {workspace.panel === "artifact" ? <ArtifactPanel workspace={workspace} /> : <Inspector workspace={workspace} />}
      </aside>}
    </div>
  );
}
