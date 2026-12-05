import { useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { CatalogModel, ModelCatalog } from "./conversation";
import { WorkspaceIcon } from "./WorkspaceIcon";
import "./model-picker.css";

function modelDetails(model: CatalogModel, selectable: boolean) {
  return [
    model.name !== model.id && model.id,
    !selectable && model.supports_tools && "Tools",
    !selectable && model.supports_reasoning && "Reasoning",
  ].filter(Boolean).join(" · ");
}

export function ModelPicker({
  catalog, value, onChange, disabled,
}: {
  catalog: ModelCatalog;
  value: string;
  onChange: (model: string) => void;
  disabled?: boolean;
}) {
  const titleId = useId();
  const valueId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
  const groups = catalog.groups.map((group) => ({
    ...group,
    matches: group.models.filter((model) => {
      const haystack = `${group.provider} ${model.name} ${model.id}`.toLowerCase();
      return terms.every((term) => haystack.includes(term));
    }),
  }));
  const selectedName = groups.find((group) => group.selectable)?.models.find((model) => model.id === value)?.name;

  return (
    <>
      <button ref={trigger} type="button" className="model-picker-trigger" aria-label="Model"
        aria-describedby={valueId} aria-haspopup="dialog" disabled={disabled} onClick={() => {
          setQuery("");
          dialog.current?.showModal();
          search.current?.focus();
        }}>
        <span id={valueId}>{selectedName || value || "Choose a model"}</span>
        <WorkspaceIcon name="chevron" />
      </button>
      {createPortal(
        <dialog ref={dialog} className="model-picker" aria-labelledby={titleId}
          onClose={(event) => {
            event.stopPropagation();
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
            {groups.filter((group) => group.matches.length || !terms.length).map((group) => (
              <section key={group.provider} aria-label={group.provider} className="model-group">
                <div className="model-group-heading">
                  <h3>{group.provider}</h3>
                  {!group.selectable && <span>Browse only</span>}
                </div>
                {group.status === "stale" && <p>Showing the last available list.</p>}
                {group.status === "unavailable" && <p>Could not load models. Refresh the page to try again.</p>}
                {group.status === "ready" && !group.models.length && <p>No compatible models found.</p>}
                {group.matches.map((model) => {
                  const details = modelDetails(model, group.selectable);
                  return (
                    <button key={model.id} type="button" className="model-option" aria-label={model.name}
                      aria-current={group.selectable && value === model.id ? "true" : undefined}
                      disabled={!group.selectable} onClick={() => {
                        onChange(model.id);
                        dialog.current?.close();
                      }}>
                      <span>{model.name}</span>
                      {details && <small>{details}</small>}
                    </button>
                  );
                })}
              </section>
            ))}
          </div>
        </dialog>,
        document.body,
      )}
    </>
  );
}
