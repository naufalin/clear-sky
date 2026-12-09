import { useEffect, useState, type FormEvent, type Ref } from "react";
import { AppearanceControl } from "./AppearanceControl";
import { conversationUrl, listConversations, renameConversation, type ConversationSummary } from "./conversation";
import { DailyRequestUsage } from "./DailyRequestUsage";
import { McpSettingsLink } from "./McpSettings";
import { WorkspaceIcon } from "./WorkspaceIcon";
import { ProviderSettingsLink } from "./ProviderSettings";
import { SignOutButton } from "./SessionGate";

const pageSize = 20;
const dateLabel = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" });

export function ConversationHistory({ activeId, open, motion, refresh, closeButtonRef, onClose, onRename, username, isOwner, waitingForRun }: {
  activeId: string | null;
  open: boolean;
  motion: boolean;
  refresh: number;
  closeButtonRef: Ref<HTMLButtonElement>;
  onClose: (pointer: boolean) => void;
  onRename: (title: string) => void;
  username: string;
  isOwner: boolean;
  waitingForRun: boolean;
}) {
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const [rows, setRows] = useState<ConversationSummary[]>([]);
  const [hasOlder, setHasOlder] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const [editing, setEditing] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [saving, setSaving] = useState(false);
  const [renameError, setRenameError] = useState("");

  useEffect(() => {
    const request = new AbortController();
    setLoading(true);
    setError("");
    void listConversations(query, pageSize + 1, page * pageSize, request.signal).then((items) => {
      if (request.signal.aborted) return;
      setHasOlder(items.length > pageSize);
      setRows(items.slice(0, pageSize));
    }).catch(() => {
      if (!request.signal.aborted) setError("Could not load conversation history.");
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [query, page, refresh, reload]);

  async function saveTitle(event: FormEvent<HTMLFormElement>, id: string) {
    event.preventDefault();
    if (!title.trim() || saving) return;
    setSaving(true);
    setRenameError("");
    try {
      await renameConversation(id, title.trim());
      if (activeId === id) onRename(title.trim());
      setEditing(null);
      setReload((value) => value + 1);
    } catch {
      setRenameError("Could not save the conversation title.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <aside className="history" id="conversation-history" aria-label="Conversation history"
      data-motion={motion} data-open={open} inert={!open}>
      <header className="history-header">
        <span className="brand-mark" aria-hidden="true"><i /><i /><i /></span>
        <strong>Clear Sky</strong>
        <button ref={closeButtonRef} type="button" className="icon-button" aria-label="Hide sidebar" title="Hide sidebar"
          aria-controls="conversation-history" aria-expanded={open} onClick={(event) => onClose(event.detail > 0)}>
          <WorkspaceIcon name="sidebar" />
        </button>
      </header>
      <div className="history-controls">
        <a className="new-conversation" href="/"><WorkspaceIcon name="plus" />New conversation</a>
        <a className="history-compare" href="/compare"><WorkspaceIcon name="compare" />Compare agents</a>
        <div className="history-search">
          <WorkspaceIcon name="search" />
          <input
            aria-label="Search conversations"
            placeholder="Search conversations"
            type="search"
            maxLength={200}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setPage(0);
            }}
          />
        </div>
      </div>
      <div className="history-scroll" aria-busy={loading}>
        {error ? (
          <div className="history-status">
            <p role="alert">{error}</p>
            <button type="button" onClick={() => setReload((value) => value + 1)}>Retry</button>
          </div>
        ) : rows.length > 0 ? (
          <ul className="history-list">
            {rows.map((conversation) => (
              <li key={conversation.id} className="history-item" data-active={activeId === conversation.id}>
                {editing === conversation.id ? (
                  <form className="history-edit" onSubmit={(event) => void saveTitle(event, conversation.id)}>
                    <input
                      aria-label="Conversation title"
                      autoFocus
                      maxLength={100}
                      value={title}
                      onChange={(event) => setTitle(event.target.value)}
                      disabled={saving}
                    />
                    <div>
                      <button disabled={saving || !title.trim()}>Save title</button>
                      <button type="button" disabled={saving} onClick={() => setEditing(null)}>Cancel</button>
                    </div>
                    {renameError && <p role="alert">{renameError}</p>}
                  </form>
                ) : (
                  <>
                    <a href={conversationUrl(conversation.id)} aria-current={activeId === conversation.id ? "page" : undefined}>
                      <span>{conversation.title}</span>
                      <time dateTime={conversation.updated_at}>{dateLabel.format(new Date(conversation.updated_at))}</time>
                    </a>
                    <button
                      className="history-rename"
                      type="button"
                      aria-label={`Rename ${conversation.title}`}
                      title="Rename conversation"
                      onClick={() => {
                        setTitle(conversation.title);
                        setRenameError("");
                        setEditing(conversation.id);
                      }}
                    ><WorkspaceIcon name="rename" /></button>
                  </>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="history-status" role="status">
            {loading ? "Loading conversations…" : query.trim() ? "No matching conversations." : "No saved conversations yet."}
          </p>
        )}
        {!error && (page > 0 || hasOlder) && (
          <div className="history-pages">
            <button type="button" disabled={loading || page === 0} onClick={() => setPage((value) => value - 1)}>Newer</button>
            <button type="button" disabled={loading || !hasOlder} onClick={() => setPage((value) => value + 1)}>Older</button>
          </div>
        )}
      </div>
      <footer className="history-footer">
        <DailyRequestUsage refresh={refresh} waitingForRun={waitingForRun} />
        <div className="history-account">
          <span className="history-avatar" aria-hidden="true">{username.charAt(0).toUpperCase()}</span>
          <span className="history-username" title={username}>{username}</span>
          {isOwner && <ProviderSettingsLink />}
          {isOwner && <McpSettingsLink />}
          <AppearanceControl />
          <SignOutButton />
        </div>
      </footer>
    </aside>
  );
}
