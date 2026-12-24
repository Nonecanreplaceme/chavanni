import { FileText } from "lucide-react";
import React, { useState } from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import { ConfirmDialog } from "./ConfirmDialog";

type SettingsSummaryResponse = components["schemas"]["SettingsSummaryResponse"];
type DeletedFilesResponse = components["schemas"]["DeletedFilesResponse"];
type PreferencesUpdateResponse = components["schemas"]["PreferencesUpdateResponse"];

export interface StatementFilesCardProps {
  summary: SettingsSummaryResponse | null;
  onUpdatePreferences: (prefs: Record<string, string>) => Promise<PreferencesUpdateResponse>;
  onChanged: () => Promise<void>;
}

/** Whether to keep the statement files people import, and deleting the ones already saved. */
export const StatementFilesCard: React.FC<StatementFilesCardProps> = ({
  summary,
  onUpdatePreferences,
  onChanged,
}) => {
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const keep = (summary?.preferences?.keep_statements_enabled ?? "true") === "true";
  const count = summary?.raw_statements_count ?? 0;
  const canDelete = count > 0 || (summary?.resolved_inbox_files_count ?? 0) > 0;

  const run = async (action: () => Promise<string>) => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const done = await action();
      setAsking(false);
      setMessage(done);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Nothing was changed.");
    } finally {
      setBusy(false);
    }
  };

  const changeKeep = (next: boolean) =>
    run(async () => {
      await onUpdatePreferences({ keep_statements_enabled: next ? "true" : "false" });
      return next
        ? "Files you import from now on will be kept."
        : "Files you import from now on will not be kept. Files saved earlier are still here.";
    });

  const deleteAll = () =>
    run(async () => {
      const res = await apiJson<DeletedFilesResponse>("/api/settings/statements", {
        method: "DELETE",
      });
      await onChanged();
      const kept = res.kept ?? 0;
      if (kept === 0) return "Saved statements deleted.";
      return `Deleted ${res.deleted} saved ${res.deleted === 1 ? "statement" : "statements"}. Files still in the folder: ${kept}. Chavanni did not save them, an import is using them, or they could not be deleted.`;
    });

  return (
    <div className="cv-card p-5 space-y-3 text-[13px]">
      <div className="space-y-1">
        <h2 className="text-[15px] font-semibold flex items-center gap-1.5">
          <FileText className="w-4 h-4 text-[var(--cv-accent)]" aria-hidden="true" />
          <span>Original statements</span>
        </h2>
        <p className="text-[12px] text-[var(--cv-ink-muted)] leading-relaxed">
          The files you import are saved unencrypted under{" "}
          <span className="font-mono-code text-[var(--cv-ink)] break-all">
            {summary?.imports_path || "imports/"}
          </span>
          , readable only by your user account. {summary ? count : "—"}{" "}
          {summary && count === 1 ? "file" : "files"} saved,{" "}
          {summary ? ((summary.raw_statements_size_bytes ?? 0) / 1024).toFixed(1) : "—"} KB. They stay until you
          delete them.
        </p>
      </div>
      <label className="flex items-start gap-2.5">
        <input
          type="checkbox"
          checked={keep}
          disabled={busy || !summary}
          onChange={(e) => void changeKeep(e.target.checked)}
          aria-describedby="keep-statements-note"
          className="mt-0.5 h-4 w-4 accent-[var(--cv-accent)]"
        />
        <span>
          <span className="font-semibold">Keep original statement files after import</span>
          <span
            id="keep-statements-note"
            className="block text-[12px] text-[var(--cv-ink-muted)] leading-relaxed"
          >
            Saved files let you re-read an import later, for example after Chavanni learns to read
            more from it. If you turn this off, keep your own copy: you would have to upload the
            file again. Files waiting in the Inbox are kept until you approve or reject them; a rejected
            item can then not be reopened.
          </span>
        </span>
      </label>
      {canDelete && (
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            setError(null);
            setMessage(null);
            setAsking(true);
          }}
          className="px-3 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface)] text-[12px] font-semibold hover:border-[var(--cv-accent)] disabled:opacity-50"
        >
          Delete saved statements
        </button>
      )}
      {message && (
        <div
          role="status"
          className="rounded-[2px] border border-[var(--cv-gain)]/45 bg-[var(--cv-gain-soft)] px-2.5 py-1.5 text-[12px] text-[var(--cv-gain)]"
        >
          {message}
        </div>
      )}
      {error && !asking && (
        <div
          role="alert"
          className="rounded-[2px] border border-[var(--cv-error)]/50 bg-[var(--cv-error-soft)] px-2.5 py-1.5 text-[12px] text-[var(--cv-error)] break-words"
        >
          {error}
        </div>
      )}
      {asking && (
        <ConfirmDialog
          title="Delete all saved statements?"
          confirmLabel="Delete statements"
          busy={busy}
          error={error}
          onConfirm={() => void deleteAll()}
          onClose={() => setAsking(false)}
        >
          <p>
            <strong>This can&apos;t be undone.</strong> If you may need these files, check that you
            have your own copies first.
          </p>
          <ul className="list-disc pl-5 space-y-1">
            <li>Your holdings, transactions and the option to undo an import stay as they are.</li>
            <li>To re-read one of these imports later, you will have to upload its file again.</li>
            <li>
              Rejected or undone Inbox items can&apos;t be reopened. Items still waiting are not
              affected.
            </li>
            <li>Backups you already made may still contain these files.</li>
          </ul>
        </ConfirmDialog>
      )}
    </div>
  );
};
