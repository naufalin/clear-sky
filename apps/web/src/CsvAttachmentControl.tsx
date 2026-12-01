import type { ChangeEvent } from "react";
import type { CsvAttachment, CsvFile } from "./conversation";

const maxCsvBytes = 256 * 1024;

export function CsvAttachmentControl({ attached, pending, disabled, loading, onChange, onLoading, onError }: {
  attached: CsvFile | null;
  pending: CsvAttachment | null;
  disabled: boolean;
  loading: boolean;
  onChange: (file: CsvAttachment | null) => void;
  onLoading: (loading: boolean) => void;
  onError: (message: string) => void;
}) {
  async function select(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".csv")) {
      onError("Select a CSV file.");
      return;
    }
    if (file.size === 0 || file.size > maxCsvBytes) {
      onError("Use a CSV file between 1 byte and 256 KiB.");
      return;
    }
    onError("");
    onLoading(true);
    try {
      const content = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(await file.arrayBuffer());
      onChange({ filename: file.name, content });
    } catch {
      onError("The file could not be read as UTF-8.");
    } finally {
      onLoading(false);
    }
  }

  return (
    <div className="csv-attachment">
      {attached ? <span className="csv-filename">CSV attached · {attached.filename}</span> : pending ? (
        <>
          <span className="csv-filename">CSV · {pending.filename}</span>
          <button type="button" className="csv-remove" disabled={disabled}
            onClick={() => { onChange(null); onError(""); }}>Remove CSV</button>
        </>
      ) : (
        <label className="csv-picker" data-disabled={disabled}>
          {loading ? "Reading CSV…" : "Attach CSV"}
          <input type="file" accept=".csv,text/csv" aria-label="Attach CSV"
            disabled={disabled} onChange={(event) => void select(event)} />
        </label>
      )}
    </div>
  );
}
