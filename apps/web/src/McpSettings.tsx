import { useEffect, useState, type FormEvent } from "react";
import { AppearanceControl } from "./AppearanceControl";
import { apiFetch } from "./auth";
import { WorkspaceIcon } from "./WorkspaceIcon";

interface McpTool {
  name: string;
  description: string;
}

export interface McpServer {
  id: string;
  name: string;
  endpoint: string;
  requires_token: boolean;
  tools: McpTool[];
}

const path = "/api/mcp-servers";
const learnEndpoint = "https://learn.microsoft.com/api/mcp";
const maxTools = 8;

async function mcpRequest<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await apiFetch(url, options);
  if (!response.ok) {
    const error = await response.json().catch(() => null) as { detail?: string } | null;
    throw new Error(error?.detail || "Could not open MCP settings.");
  }
  return response.json() as Promise<T>;
}

function jsonRequest(method: string, body: object): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export function listMcpServers(signal: AbortSignal): Promise<McpServer[]> {
  return mcpRequest(path, { signal });
}

export function McpSettingsLink() {
  return (
    <a className="icon-button" href="/settings/mcp" aria-label="MCP servers" title="MCP servers">
      <WorkspaceIcon name="plug" />
    </a>
  );
}

function McpServerForm({ server, onSave, onCancel }: {
  server: McpServer | null;
  onSave: (saved: McpServer) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(server?.name ?? "");
  const [endpoint, setEndpoint] = useState(server?.endpoint ?? "");
  const [token, setToken] = useState("");
  const [clearToken, setClearToken] = useState(false);
  const [tools, setTools] = useState<McpTool[] | null>(server?.tools ?? null);
  const [selected, setSelected] = useState(server?.tools.map(({ name }) => name) ?? []);
  const [pending, setPending] = useState<"test" | "save" | null>(null);
  const [error, setError] = useState("");
  const connection = { endpoint: endpoint.trim(), bearer_token: clearToken ? "" : token || undefined };
  const mayKeepToken = server?.requires_token && server.endpoint === connection.endpoint;

  function resetDiscovery() {
    setTools(null);
    setSelected([]);
    setError("");
  }

  async function testConnection() {
    setPending("test");
    setError("");
    try {
      const found = await mcpRequest<McpTool[]>(`${path}/test`,
        jsonRequest("POST", { ...connection, server_id: server?.id }));
      setTools(found);
      setSelected((previous) => previous.filter((name) => found.some((tool) => tool.name === name)));
    } catch (cause) {
      resetDiscovery();
      setError(cause instanceof Error ? cause.message : "Could not test the connection.");
    } finally {
      setPending(null);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected.length || !name.trim() || !connection.endpoint || pending) return;
    setPending("save");
    setError("");
    try {
      const saved = await mcpRequest<McpServer>(server ? `${path}/${server.id}` : path,
        jsonRequest(server ? "PUT" : "POST", { ...connection, name, tools: selected }));
      onSave(saved);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save the MCP server.");
      setPending(null);
    }
  }

  return (
    <form className="provider-panel provider-form" onSubmit={(event) => void save(event)}>
      <h2>{server ? "Edit MCP server" : "Add MCP server"}</h2>
      <fieldset disabled={pending !== null}>
        <label htmlFor="mcp-name">Server name</label>
        <input id="mcp-name" maxLength={80} required value={name}
          onChange={(event) => setName(event.target.value)} />
        <label htmlFor="mcp-endpoint">Streamable HTTP endpoint</label>
        <input id="mcp-endpoint" type="url" maxLength={512} required value={endpoint}
          placeholder={learnEndpoint} autoComplete="off" onChange={(event) => {
            setEndpoint(event.target.value);
            setClearToken(false);
            resetDiscovery();
          }} />
        {!server && <button type="button" className="compare-button" onClick={() => {
          setEndpoint(learnEndpoint);
          setName("Microsoft Learn");
          setToken("");
          resetDiscovery();
        }}>Use Microsoft Learn</button>}
        <label htmlFor="mcp-token">Bearer token (optional)</label>
        <input id="mcp-token" type="password" maxLength={2048} autoComplete="new-password"
          value={token} disabled={clearToken} placeholder={mayKeepToken ? "Leave blank to keep saved token" : undefined}
          onChange={(event) => { setToken(event.target.value); resetDiscovery(); }} />
        {mayKeepToken && <label className="provider-check">
          <input type="checkbox" checked={clearToken} onChange={(event) => {
            setClearToken(event.target.checked);
            setToken("");
            resetDiscovery();
          }} /> Clear saved token
        </label>}
        <button type="button" className="compare-button" disabled={!connection.endpoint}
          onClick={() => void testConnection()}>{pending === "test" ? "Testing…" : "Test connection"}</button>
        {tools && (
          <div className="provider-models" role="group" aria-label="Available MCP tools">
            <p role="status">{tools.length ? "Select up to eight read-only tools that you trust." : "The server returned no supported tools."}</p>
            {tools.length > 0 && <div className="provider-model-options">
              {tools.map((tool) => (
                <label className="provider-check" key={tool.name}>
                  <input type="checkbox" checked={selected.includes(tool.name)}
                    disabled={selected.length >= maxTools && !selected.includes(tool.name)}
                    onChange={(event) => setSelected(event.target.checked
                      ? [...selected, tool.name]
                      : selected.filter((item) => item !== tool.name))} />
                  <span>{tool.name}{tool.description && <small>{tool.description}</small>}</span>
                </label>
              ))}
            </div>}
          </div>
        )}
        {error && <p className="provider-error" role="alert">{error}</p>}
        <div className="provider-actions">
          <button className="compare-primary" type="submit" disabled={!selected.length || !name.trim()}>
            {pending === "save" ? "Saving…" : "Save server"}
          </button>
          <button className="compare-button" type="button" onClick={onCancel}>Cancel</button>
        </div>
      </fieldset>
    </form>
  );
}

export function McpSettings({ isOwner }: { isOwner: boolean }) {
  const [servers, setServers] = useState<McpServer[] | null>(null);
  const [editing, setEditing] = useState<McpServer | null | undefined>(undefined);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!isOwner) return;
    const request = new AbortController();
    void listMcpServers(request.signal).then(setServers).catch(() => {
      if (!request.signal.aborted) setError("Could not load MCP servers.");
    });
    return () => request.abort();
  }, [isOwner]);

  function saveServer(server: McpServer) {
    setServers((previous) => [...(previous ?? []).filter(({ id }) => id !== server.id), server]
      .sort((a, b) => a.name.localeCompare(b.name)));
    setEditing(undefined);
  }

  return (
    <main className="provider-settings">
      <nav aria-label="Workspace" className="provider-navigation">
        <a href="/">← Chat</a>
        {isOwner && <a href="/settings/providers">Model providers</a>}
        <AppearanceControl />
      </nav>
      <header className="provider-heading">
        <h1>MCP servers</h1>
        {servers && editing === undefined &&
          <button className="compare-primary" onClick={() => setEditing(null)}>Add MCP server</button>}
      </header>
      {!isOwner && <p>Only the owner can manage MCP servers.</p>}
      {error && <p className="provider-error" role="alert">{error}</p>}
      {isOwner && !servers && !error && <p role="status">Loading MCP servers…</p>}
      {servers && <p>Clear Sky sends tool arguments to the MCP server and tool results to the model provider.</p>}
      {editing !== undefined && <McpServerForm key={editing?.id ?? "new"} server={editing}
        onSave={saveServer} onCancel={() => setEditing(undefined)} />}
      {servers?.length === 0 && editing === undefined && <p>No MCP servers have been added.</p>}
      <div className="provider-list">
        {servers?.map((server) => (
          <section className="provider-panel provider-card" key={server.id}>
            <div>
              <h2>{server.name}</h2>
              <p>{server.endpoint}</p>
              <p>{server.tools.map(({ name }) => name).join(", ")}</p>
              <p>{server.requires_token ? "Bearer token saved" : "No authentication"}</p>
            </div>
            {editing === undefined && <button type="button" className="compare-button"
              onClick={() => setEditing(server)}>Edit <span className="visually-hidden">{server.name}</span></button>}
          </section>
        ))}
      </div>
    </main>
  );
}
