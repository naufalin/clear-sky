import { useEffect, useState, type FormEvent } from "react";
import { AppearanceControl } from "./AppearanceControl";
import { apiFetch } from "./auth";
import type { CatalogModel, ProviderId } from "./conversation";
import { WorkspaceIcon } from "./WorkspaceIcon";
import "./provider-settings.css";

interface Provider {
  id: ProviderId;
  name: string;
  base_url: string;
  models: string[];
  tool_models: string[];
  enabled: boolean;
  key_source: "environment" | "saved";
}

interface Settings {
  can_save: boolean;
  providers: Provider[];
}

const path = "/api/provider-settings";

async function settingsRequest<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await apiFetch(url, options);
  if (!response.ok) {
    const error = await response.json().catch(() => null) as { detail?: string } | null;
    throw new Error(error?.detail || "Could not load provider settings.");
  }
  return response.json() as Promise<T>;
}

function jsonRequest(method: string, body: object): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export function ProviderSettingsLink() {
  return (
    <a className="icon-button" href="/settings/providers" aria-label="Model providers" title="Model providers">
      <WorkspaceIcon name="settings" />
    </a>
  );
}

function ProviderForm({ provider, onSave, onCancel }: {
  provider: Provider | null;
  onSave: (saved: Provider) => void;
  onCancel: () => void;
}) {
  const id = provider?.id.slice("custom-".length);
  const [name, setName] = useState(provider?.name ?? "");
  const [baseUrl, setBaseUrl] = useState(provider?.base_url ?? "");
  const [apiKey, setApiKey] = useState("");
  const [enabled, setEnabled] = useState(provider?.enabled ?? true);
  const [models, setModels] = useState(provider?.models ?? []);
  const [toolModels, setToolModels] = useState(provider?.tool_models ?? []);
  const [discovered, setDiscovered] = useState<CatalogModel[]>([]);
  const [manual, setManual] = useState("");
  const [pending, setPending] = useState<"test" | "save" | null>(null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  const endpoint = { base_url: baseUrl.trim(), api_key: apiKey || undefined };
  const choices = [...discovered, ...models.filter((model) => !discovered.some(({ id }) => id === model))
    .map((id) => ({ id, name: id, supports_tools: null }))];

  async function testConnection() {
    setPending("test");
    setError("");
    setStatus("");
    try {
      const found = await settingsRequest<CatalogModel[]>(`${path}/test`,
        jsonRequest("POST", { ...endpoint, connection_id: id }));
      setDiscovered(found);
      setStatus(found.length ? `Found ${found.length} models. Select models to show in the picker.`
        : "The provider returned no compatible models. You can enter a model ID.");
    } catch (cause) {
      setDiscovered([]);
      setError(cause instanceof Error ? cause.message : "Could not test the connection.");
    } finally {
      setPending(null);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!models.length || pending) return;
    setPending("save");
    setError("");
    try {
      const saved = await settingsRequest<Provider>(id ? `${path}/${id}` : path,
        jsonRequest(id ? "PUT" : "POST", { ...endpoint, name, models, tool_models: toolModels, enabled }));
      onSave(saved);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save the provider.");
      setPending(null);
    }
  }

  function addModel() {
    const model = manual.trim();
    if (!/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/.test(model)) {
      setError("Enter a valid model ID.");
      return;
    }
    setModels((previous) => previous.includes(model) ? previous : [...previous, model]);
    setManual("");
    setError("");
  }

  return (
    <form className="provider-form provider-panel" onSubmit={(event) => void save(event)}>
      <h2>{provider ? `Edit ${provider.name}` : "Add an OpenAI-compatible provider"}</h2>
      <fieldset disabled={pending !== null}>
        <label htmlFor="provider-name">Provider name</label>
        <input id="provider-name" value={name} maxLength={80} required onChange={(event) => setName(event.target.value)} />
        <label htmlFor="provider-url">Base URL</label>
        <input id="provider-url" type="url" value={baseUrl} required maxLength={512}
          placeholder="https://api.subq.ai/v1" spellCheck={false} onChange={(event) => {
            setBaseUrl(event.target.value);
            setDiscovered([]);
            if (event.target.value.trim().replace(/\/$/, "") !== provider?.base_url) setToolModels([]);
            setStatus("");
          }} />
        <label htmlFor="provider-key">API key</label>
        <input id="provider-key" type="password" value={apiKey} required={!id || baseUrl.trim().replace(/\/$/, "") !== provider?.base_url}
          maxLength={2048} autoComplete="new-password" placeholder={id ? "Enter a new key to replace the saved key" : ""}
          onChange={(event) => { setApiKey(event.target.value); setDiscovered([]); setStatus(""); }} />
        <button type="button" className="compare-button" disabled={!baseUrl.trim() || (!id && !apiKey)}
          onClick={() => void testConnection()}>{pending === "test" ? "Testing…" : "Test connection"}</button>
        {status && <p role="status">{status}</p>}
        <div className="provider-models" role="group" aria-label="Available models">
          <strong>Models in the picker</strong>
          {choices.length > 0 && <div className="provider-model-options">
            {choices.map((model) => {
              const selected = models.includes(model.id);
              return (
                <div key={model.id} className="provider-model-option">
                  <label className="provider-check">
                    <input type="checkbox" checked={selected} onChange={(event) => {
                      if (event.target.checked) {
                        setModels([...models, model.id]);
                        if (model.supports_tools) setToolModels([...toolModels, model.id]);
                      } else {
                        setModels(models.filter((id) => id !== model.id));
                        setToolModels(toolModels.filter((id) => id !== model.id));
                      }
                    }} />
                    <span>{model.name}{model.id !== model.name && <small>{model.id}</small>}</span>
                  </label>
                  {selected && <label className="provider-check">
                    <input type="checkbox" aria-label={`Tools for ${model.name}`}
                      checked={toolModels.includes(model.id)} onChange={(event) =>
                        setToolModels(event.target.checked ? [...toolModels, model.id] : toolModels.filter((id) => id !== model.id))
                      } />
                    Tools
                  </label>}
                </div>
              );
            })}
          </div>}
          <label htmlFor="provider-model">Model ID</label>
          <div className="provider-actions">
            <input id="provider-model" value={manual} maxLength={128} spellCheck={false}
              placeholder="Enter a model ID" onChange={(event) => setManual(event.target.value)}
              onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); addModel(); } }} />
            <button type="button" className="compare-button" disabled={!manual.trim()} onClick={addModel}>Add model</button>
          </div>
        </div>
        <label className="provider-check"><input type="checkbox" checked={enabled}
          onChange={(event) => setEnabled(event.target.checked)} />Enable for Chat and Compare</label>
        {error && <p className="provider-error" role="alert">{error}</p>}
        <div className="provider-actions">
          <button className="compare-primary" type="submit" disabled={!models.length}>
            {pending === "save" ? "Saving…" : "Save provider"}
          </button>
          <button type="button" className="compare-button" onClick={onCancel}>Cancel</button>
        </div>
      </fieldset>
    </form>
  );
}

export function ProviderSettings({ isOwner }: { isOwner: boolean }) {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [editing, setEditing] = useState<Provider | null | undefined>(undefined);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!isOwner) return;
    const request = new AbortController();
    void settingsRequest<Settings>(path, { signal: request.signal }).then(setSettings).catch((cause: unknown) => {
      if (!request.signal.aborted) setError(cause instanceof Error ? cause.message : "Could not load provider settings.");
    });
    return () => request.abort();
  }, [isOwner]);

  function saved(provider: Provider) {
    setSettings((previous) => previous && ({
      ...previous, providers: [...previous.providers.filter(({ id }) => id !== provider.id), provider],
    }));
    setEditing(undefined);
  }

  return (
    <main className="provider-settings">
      <nav aria-label="Workspace" className="provider-navigation">
        <a href="/">← Chat</a>
        <a href="/compare">Compare</a>
        {isOwner && <a href="/settings/mcp">MCP servers</a>}
        <AppearanceControl />
      </nav>
      <header className="provider-heading">
        <h1>Model providers</h1>
        {settings?.can_save && editing === undefined &&
          <button className="compare-primary" onClick={() => setEditing(null)}>Add provider</button>}
      </header>
      {!isOwner && <p>Only the owner can manage providers.</p>}
      {error && <p className="provider-error" role="alert">{error}</p>}
      {isOwner && !settings && !error && <p role="status">Loading providers…</p>}
      {settings && !settings.can_save &&
        <p>Set <code>CLEAR_SKY_PROVIDER_ENCRYPTION_KEY</code> on the API server to save providers.</p>}
      {editing !== undefined && <ProviderForm key={editing?.id ?? "new"} provider={editing}
        onSave={saved} onCancel={() => setEditing(undefined)} />}
      {settings?.providers.length === 0 && editing === undefined && <p>No custom providers have been added.</p>}
      <div className="provider-list">
        {settings?.providers.map((provider) => (
          <section className="provider-panel provider-card" key={provider.id}>
            <div>
              <h2>{provider.name}</h2>
              <p>{provider.base_url}</p>
              <p>{provider.models.join(", ")}</p>
              {provider.tool_models.length > 0 && <p>Tools enabled for {provider.tool_models.length} {provider.tool_models.length === 1 ? "model" : "models"}</p>}
              <p>{provider.key_source === "environment" ? "API key from environment" : provider.enabled ? "Enabled" : "Disabled"}</p>
            </div>
            {provider.key_source === "saved" && settings.can_save && editing === undefined &&
              <button type="button" className="compare-button" onClick={() => setEditing(provider)}>Edit</button>}
          </section>
        ))}
      </div>
    </main>
  );
}
