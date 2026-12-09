import { useEffect, useRef, useState } from "react";
import { ArtifactWorkspace, type ArtifactView } from "./ArtifactWorkspace";
import { type AgentSettings, type Pair, type Side, sideNames, sides } from "./comparison";
import { effortLabels, modelCanUseMcp, reasoningFor, type ArtifactVersion, type ModelCatalog } from "./conversation";
import type { LaneState } from "./CompareLane";
import { ModelPicker } from "./ModelPicker";
import type { McpServer } from "./McpSettings";
import { WorkspaceIcon } from "./WorkspaceIcon";

export function CompareSettings({
  side, initial, catalog, mcpServers, onSave, onClose,
}: {
  side: Side;
  initial: AgentSettings;
  catalog: ModelCatalog;
  mcpServers?: McpServer[] | "loading" | "error";
  onSave: (settings: AgentSettings) => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState(initial);
  const reasoning = reasoningFor(catalog, draft);
  const canUseMcp = modelCanUseMcp(catalog, draft);
  const mcpNeedsTools = Boolean(draft.mcp_server_id) && !canUseMcp;
  const servers = Array.isArray(mcpServers) ? mcpServers : [];
  useEffect(() => { dialog.current?.showModal(); }, []);

  return (
    <dialog ref={dialog} className="compare-dialog" aria-labelledby="compare-settings-title" onClose={onClose}>
      <header className="compare-dialog-header">
        <h2 id="compare-settings-title">{sideNames[side]} settings</h2>
        <button type="button" className="icon-button" aria-label="Close settings"
          onClick={() => dialog.current?.close()}><WorkspaceIcon name="close" /></button>
      </header>
      <form className="compare-settings" onSubmit={(event) => {
        event.preventDefault();
        if (mcpNeedsTools) return;
        onSave(draft);
        dialog.current?.close();
      }}>
        <div className="compare-model-setting">
          <span>Model</span>
          <ModelPicker catalog={catalog} value={draft} onChange={(selection) => {
            if (selection.model !== draft.model || selection.provider !== draft.provider) {
              setDraft({ ...draft, ...selection, reasoning_effort: undefined });
            }
          }} />
        </div>
        {reasoning && <label>Reasoning effort
          <select value={draft.reasoning_effort ?? ""} onChange={(event) => setDraft({
            ...draft, reasoning_effort: reasoning.efforts.find((option) => option === event.target.value),
          })}>
            <option value="">{reasoning.default ? `Default (${effortLabels[reasoning.default]})` : "Model default"}</option>
            {reasoning.efforts.map((option) => <option key={option} value={option}>{effortLabels[option]}</option>)}
          </select>
        </label>}
        {mcpServers && <label>MCP tools
          <select value={draft.mcp_server_id ?? ""} onChange={(event) => setDraft({
            ...draft, mcp_server_id: event.target.value || undefined,
          })}>
            <option value="">Built-in tools</option>
            {draft.mcp_server_id && !servers.some(({ id }) => id === draft.mcp_server_id) &&
              <option value={draft.mcp_server_id}>Saved MCP server</option>}
            {servers.map((server) => <option key={server.id} value={server.id}
              disabled={!canUseMcp}>{server.name}</option>)}
          </select>
        </label>}
        {mcpServers === "loading" && <p role="status">Loading MCP servers…</p>}
        {mcpServers === "error" && <p role="status">Could not load MCP servers.</p>}
        {Array.isArray(mcpServers) && !mcpServers.length && <a href="/settings/mcp">Manage MCP servers</a>}
        {mcpNeedsTools && <p role="status">Choose a remote model that supports tools or select Built-in tools.</p>}
        <label>System prompt<textarea rows={4} value={draft.system_prompt ?? ""}
          onChange={(event) => setDraft({ ...draft, system_prompt: event.target.value || null })} /></label>
        <button className="compare-primary" type="submit" disabled={mcpNeedsTools}>Save settings</button>
      </form>
    </dialog>
  );
}

export interface ArtifactSelection {
  side: Side;
  version: ArtifactVersion;
}

export function CompareArtifact({
  selection, lanes, onSelect, onClose,
}: {
  selection: ArtifactSelection;
  lanes: Pair<LaneState>;
  onSelect: (selected: ArtifactSelection) => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [view, setView] = useState<ArtifactView>("preview");
  const lane = lanes[selection.side];
  const otherSide = selection.side === 0 ? 1 : 0;
  const otherLane = lanes[otherSide];
  const message = lane.messages.find((item) => item.artifacts.some((version) => version.id === selection.version.id));
  const turnId = lane.runs.find((run) => run.assistant_message_id === message?.id)?.comparison_turn_id;
  const counterpart = turnId ? otherLane.runs.find(
    (run) => run.comparison_turn_id === turnId && run.assistant_message_id !== null,
  ) : undefined;
  const otherVersion = otherLane.messages.find((item) => item.id === counterpart?.assistant_message_id)
    ?.artifacts.find((version) => !version.filename);
  useEffect(() => { dialog.current?.showModal(); }, []);

  if (!lane.id) return null;
  return (
    <dialog ref={dialog} className="compare-dialog compare-artifact" aria-label="Comparison artifact preview"
      onClose={onClose}>
      <div className="compare-artifact-agents" role="group" aria-label="Artifact agent">
        {sides.map((side) => <button key={side} type="button" className="compare-button"
          aria-pressed={side === selection.side} disabled={side !== selection.side && !otherVersion}
          onClick={() => {
            if (side !== selection.side && otherVersion) {
              onSelect({ side, version: otherVersion });
              setView("preview");
            }
          }}>{sideNames[side]}</button>)}
        {!otherVersion && <span>The other agent has no artifact for this turn.</span>}
      </div>
      <ArtifactWorkspace conversationId={lane.id}
        versions={lane.messages.flatMap((item) => item.artifacts.filter((version) => !version.filename))}
        selected={selection.version} view={view} onSelect={(version) => onSelect({ side: selection.side, version })}
        onView={setView} onClose={() => dialog.current?.close()} />
    </dialog>
  );
}
