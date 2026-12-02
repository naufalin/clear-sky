import { ArtifactPanel, Composer, History, Icon, Inspector, Transcript, WorkspaceTitle, useWorkspace } from "./shared";

export function Workbench() {
  const workspace = useWorkspace("workbench");
  return (
    <div className="workspace-shell workbench" data-inspecting={workspace.inspecting} data-history-open={workspace.historyOpen}>
      {workspace.historyOpen && <button type="button" className="overlay-shade mobile-shade" aria-label="Dismiss conversations" onClick={() => workspace.setHistoryOpen(false)} />}
      <aside className="history-slot">
        <History workspace={workspace} onClose={() => workspace.setHistoryOpen(false)}>
          <footer className="history-footer"><span className="local-dot" />Local workspace</footer>
        </History>
      </aside>
      <main className="main-workspace">
        <WorkspaceTitle workspace={workspace}>
          <button type="button" className="tool-button" aria-label="Open run inspector" aria-expanded={workspace.inspecting && workspace.panel === "run"} onClick={() => workspace.openRun()}>
            <Icon name="layers" size={16} /><span>Runs</span>
          </button>
          <button type="button" className="tool-button" aria-expanded={workspace.inspecting && workspace.panel === "artifact"} onClick={() => workspace.openArtifact()}>
            <Icon name="chart" size={16} /><span>Artifacts</span>
          </button>
        </WorkspaceTitle>
        {workspace.thread.attachment && <div className="workbench-file">
          <Icon name="file" size={16} /><span>{workspace.thread.attachment.name}</span><small>{workspace.thread.attachment.rows} rows</small>
        </div>}
        <div className="transcript-scroll"><Transcript workspace={workspace} /></div>
        <Composer workspace={workspace} />
      </main>
      {workspace.inspecting && <aside className="context-slot">
        {workspace.panel === "run" ? <Inspector workspace={workspace} /> : <ArtifactPanel workspace={workspace} />}
      </aside>}
    </div>
  );
}
