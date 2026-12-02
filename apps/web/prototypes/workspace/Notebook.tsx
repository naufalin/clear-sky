import { ArtifactPanel, Brand, Composer, History, HistoryTrigger, Icon, Inspector, Transcript, useWorkspace } from "./shared";

export function Notebook() {
  const workspace = useWorkspace("notebook");
  return (
    <div className="workspace-shell notebook">
      <header className="notebook-top">
        <Brand />
        <div>
          <HistoryTrigger workspace={workspace} text />
          <button type="button" className="tool-button notebook-new" onClick={workspace.newThread}><Icon name="plus" size={16} />New</button>
        </div>
      </header>
      <main className="notebook-main">
        <div className="notebook-scroll">
          <div className="notebook-page">
            <header className="notebook-heading">
              <h1>{workspace.thread.title}</h1>
              <div className="notebook-meta">
                {workspace.thread.attachment && <span><Icon name="file" size={15} />{workspace.thread.attachment.name}<span className="meta-separator" />{workspace.thread.attachment.rows} rows</span>}
                {workspace.run && <button type="button" className="tool-button" aria-label="Open run inspector" onClick={() => workspace.openRun()}><Icon name="layers" size={16} />Run details</button>}
              </div>
            </header>
            <Transcript workspace={workspace} embedded />
            {workspace.artifact && <ArtifactPanel workspace={workspace} inline />}
          </div>
        </div>
        <Composer workspace={workspace} />
      </main>
      {workspace.historyOpen && <div className="notebook-overlay">
        <button type="button" className="overlay-shade" aria-label="Dismiss conversations" onClick={() => workspace.setHistoryOpen(false)} />
        <aside className="notebook-history"><History workspace={workspace} onClose={() => workspace.setHistoryOpen(false)} /></aside>
      </div>}
      {workspace.inspecting && <div className="notebook-overlay">
        <button type="button" className="overlay-shade" aria-label="Dismiss run inspector" onClick={() => workspace.setInspecting(false)} />
        <aside className="notebook-inspector"><Inspector workspace={workspace} /></aside>
      </div>}
    </div>
  );
}
