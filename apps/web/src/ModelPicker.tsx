import { useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { providerLabel, type ModelCatalog, type ModelSelection } from "./conversation";
import { WorkspaceIcon } from "./WorkspaceIcon";
import "./model-picker.css";

export function ModelPicker({
  catalog, value, onChange, disabled,
}: {
  catalog: ModelCatalog;
  value: ModelSelection;
  onChange: (selection: ModelSelection) => void;
  disabled?: boolean;
}) {
  const titleId = useId();
  const valueId = useId();
  const providerId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
  const groups = open ? catalog.groups.map((group) => ({
    ...group,
    matches: group.models.filter((model) => {
      const capability = group.tools_enabled && model.supports_tools ? "tools" : "text only";
      const haystack = `${group.provider} ${model.name} ${model.id} ${capability}`.toLowerCase();
      return terms.every((term) => haystack.includes(term));
    }),
  })) : [];
  const selectedName = catalog.groups.find((group) => group.provider_id === value.provider)
    ?.models.find((model) => model.id === value.model)?.name;
  const modelName = selectedName || value.model || "Choose a model";
  const providerName = providerLabel(value.provider, catalog);

  return (
    <>
      <button ref={trigger} type="button" className="model-picker-trigger" aria-label="Model"
        aria-describedby={`${valueId} ${providerId}`} title={`${modelName} · ${providerName}`}
        aria-haspopup="dialog" disabled={disabled} onClick={() => {
          setQuery("");
          setOpen(true);
          dialog.current?.showModal();
          search.current?.focus();
        }}>
        <span id={valueId}>{modelName}</span>
        <WorkspaceIcon name="chevron" />
      </button>
      <span className="visually-hidden" id={providerId}>{providerName}</span>
      {createPortal(
        <dialog ref={dialog} className="model-picker" aria-labelledby={titleId}
          onClose={(event) => {
            event.stopPropagation();
            setOpen(false);
            trigger.current?.focus();
          }}>
          <div className="model-picker-header">
            <div>
              <h2 id={titleId}>Select model</h2>
              <button type="button" className="icon-button" aria-label="Close model picker"
                onClick={() => dialog.current?.close()}><WorkspaceIcon name="close" /></button>
            </div>
            <input ref={search} type="search" aria-label="Search models" placeholder="Search models"
              value={query} onChange={(event) => setQuery(event.target.value)} />
          </div>
          <div className="model-groups">
            {terms.length > 0 && groups.every((group) => !group.matches.length) &&
              <p role="status">No models match your search.</p>}
            {groups.filter((group) => group.matches.length || !terms.length).map((group) => {
              const showModelTools = group.provider_id !== "openai" && group.provider_id !== "deterministic";
              return (
                <section key={group.provider_id} aria-label={group.provider} className="model-group">
                  <div className="model-group-heading">
                    <h3>{group.provider}</h3>
                    {!group.tools_enabled && <span>Text only</span>}
                  </div>
                  {group.status === "stale" && <p>Showing the last available list.</p>}
                  {group.status === "unavailable" && <p>Could not load models. Refresh the page to try again.</p>}
                  {group.status === "ready" && !group.models.length && <p>No compatible models found.</p>}
                  {group.matches.map((model) => (
                    <button key={model.id} type="button" className="model-option" aria-label={model.name}
                      aria-description={showModelTools ? (model.supports_tools ? "Tools" : "Text only") : undefined}
                      aria-current={group.provider_id === value.provider && value.model === model.id ? "true" : undefined}
                      disabled={!group.selectable} onClick={() => {
                        onChange({ provider: group.provider_id, model: model.id });
                        dialog.current?.close();
                      }}>
                      <span className="model-option-label">
                        <span>{model.name}</span>
                        {showModelTools && group.tools_enabled &&
                          <small>{model.supports_tools ? "Tools" : "Text only"}</small>}
                      </span>
                      {model.id !== model.name && <small>{model.id}</small>}
                    </button>
                  ))}
                </section>
              );
            })}
          </div>
        </dialog>,
        document.body,
      )}
    </>
  );
}
