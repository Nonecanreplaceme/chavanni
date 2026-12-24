import { Lock } from "lucide-react";
import React, { useState } from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import { ConfirmDialog } from "./ConfirmDialog";

type SecondBackupFolderDto = components["schemas"]["SecondBackupFolderDto"];
type DeletedFilesResponse = components["schemas"]["DeletedFilesResponse"];

export interface SecondBackupEncryptionProps {
  status: SecondBackupFolderDto;
  onChanged: () => Promise<void>;
}

const MIN_PASSPHRASE = 12;
const ENCRYPTION_URL = "/api/settings/second-backup/encryption";
const INPUT =
  "mt-1 w-full px-2.5 py-1.5 rounded-[2px] border border-[var(--cv-rule)] bg-[var(--cv-surface)]";
const PRIMARY =
  "px-3 py-1.5 rounded-[2px] bg-[var(--cv-accent)] hover:bg-[var(--cv-accent-hover)] text-[var(--cv-accent-ink)] text-[12px] font-semibold disabled:opacity-50";
const SECONDARY =
  "px-3 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface)] text-[12px] hover:border-[var(--cv-accent)] disabled:opacity-50";

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong. Nothing was changed.";
}

export const SecondBackupEncryption: React.FC<SecondBackupEncryptionProps> = ({
  status,
  onChanged,
}) => {
  const [editing, setEditing] = useState(false);
  const [passphrase, setPassphrase] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [asking, setAsking] = useState<"turn-off" | "delete-plain" | null>(null);

  const mustEnter = Boolean(status.encryption_error);
  const showForm = editing || mustEnter;

  const run = async (action: () => Promise<string>) => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const done = await action();
      setAsking(null);
      setEditing(false);
      setPassphrase("");
      setAgain("");
      await onChanged();
      setMessage(done);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const save = (event: React.FormEvent) => {
    event.preventDefault();
    setMessage(null);
    if (passphrase.length < MIN_PASSPHRASE) {
      setError(`The passphrase must be at least ${MIN_PASSPHRASE} characters long.`);
      return;
    }
    if (passphrase !== again) {
      setError("The passphrases did not match.");
      return;
    }
    void run(async () => {
      await apiJson<SecondBackupFolderDto>(ENCRYPTION_URL, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ passphrase }),
      });
      return "Passphrase saved. New copies will be encrypted with it.";
    });
  };

  const turnOff = () =>
    run(async () => {
      await apiJson<SecondBackupFolderDto>(ENCRYPTION_URL, { method: "DELETE" });
      return "Encryption is off. New copies in this folder will not be encrypted.";
    });

  const deletePlain = () =>
    run(async () => {
      const res = await apiJson<DeletedFilesResponse>("/api/settings/second-backup/plain-copies", {
        method: "DELETE",
      });
      const done = `Deleted ${res.deleted} unencrypted ${res.deleted === 1 ? "copy" : "copies"}.`;
      const kept = res.kept ?? 0;
      if (kept === 0) return done;
      return `${done} Readable files still there: ${kept}. Chavanni did not write them, they were changed, or they could not be deleted. Check the .db files in the daily and monthly subfolders.`;
    });

  const openDialog = (which: "turn-off" | "delete-plain") => {
    setError(null);
    setMessage(null);
    setAsking(which);
  };

  return (
    <section
      aria-label="Encryption for the second backup folder"
      className="border-t border-[var(--cv-rule)] pt-3 space-y-2.5"
    >
      <div className="space-y-0.5">
        <h3 className="text-[13.5px] font-semibold flex items-center gap-1.5">
          <Lock className="w-3.5 h-3.5 text-[var(--cv-accent)]" aria-hidden="true" />
          <span>
            {!status.encrypted
              ? "Encrypt copies here"
              : status.configured_path
                ? "Encryption is on"
                : "Encryption is on for the next folder you choose"}
          </span>
        </h3>
        <p className="text-[12px] text-[var(--cv-ink-muted)] leading-relaxed">
          {status.encrypted
            ? "Each copy is a complete backup, including saved statements. To restore one on any computer, use the restore form below with its passphrase."
            : "Recommended for a cloud drive or a disk that leaves your home. Each copy becomes a complete backup, including saved statements, that opens on any computer with your passphrase. The 7 newest daily and 3 newest monthly copies are kept."}
        </p>
      </div>

      {showForm ? (
        <form onSubmit={save} className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="block">
            <span className="text-[12px] text-[var(--cv-ink-muted)]">Folder passphrase</span>
            <input
              type="password"
              value={passphrase}
              autoComplete="new-password"
              onChange={(e) => setPassphrase(e.target.value)}
              className={INPUT}
            />
          </label>
          <label className="block">
            <span className="text-[12px] text-[var(--cv-ink-muted)]">Folder passphrase again</span>
            <input
              type="password"
              value={again}
              autoComplete="new-password"
              onChange={(e) => setAgain(e.target.value)}
              className={INPUT}
            />
          </label>
          <p className="sm:col-span-2 text-[12px] leading-relaxed">
            <strong>Save this passphrase somewhere other than this computer.</strong> If you lose
            it, nobody can open these copies.
            {status.encrypted &&
              " Copies already in the folder keep the passphrase they were made with."}
          </p>
          <div className="sm:col-span-2 flex flex-wrap gap-2">
            <button type="submit" disabled={busy} className={PRIMARY}>
              {status.encrypted ? "Save passphrase" : "Turn on encryption"}
            </button>
            {mustEnter ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => openDialog("turn-off")}
                className={SECONDARY}
              >
                Turn off encryption
              </button>
            ) : (
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setEditing(false);
                  setError(null);
                  setPassphrase("");
                  setAgain("");
                }}
                className={SECONDARY}
              >
                Cancel
              </button>
            )}
          </div>
        </form>
      ) : (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={busy || !status.available}
            onClick={() => {
              setMessage(null);
              setEditing(true);
            }}
            className={SECONDARY}
          >
            {status.encrypted ? "Change passphrase" : "Set a passphrase"}
          </button>
          {status.encrypted && (
            <button
              type="button"
              disabled={busy}
              onClick={() => openDialog("turn-off")}
              className={SECONDARY}
            >
              Turn off encryption
            </button>
          )}
        </div>
      )}

      {status.encrypted && status.available && !status.latest_encrypted && !mustEnter && (
        <p className="text-[12px] leading-relaxed">
          The next backup makes an encrypted copy, or use Run backup now above.
        </p>
      )}

      {status.encrypted && status.plain_copies && (
        <div className="rounded-[2px] border border-[var(--cv-warning)]/60 bg-[var(--cv-warning-soft)]/60 p-2.5 space-y-2 text-[12px]">
          <p>
            Older copies in this folder are not encrypted.
            {!status.latest_encrypted &&
              " You can delete them after the next backup."}
          </p>
          {status.latest_encrypted && !mustEnter && (
            <button
              type="button"
              disabled={busy}
              onClick={() => openDialog("delete-plain")}
              className={SECONDARY}
            >
              Delete unencrypted copies
            </button>
          )}
        </div>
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

      {asking === "turn-off" && (
        <ConfirmDialog
          title="Turn off encryption?"
          confirmLabel="Turn off"
          busy={busy}
          error={error}
          onConfirm={() => void turnOff()}
          onClose={() => setAsking(null)}
        >
          <p>
            Anyone who can open this folder will be able to read new copies, including PANs and
            holdings.
          </p>
          <p>Encrypted copies already there stay, and you still need their passphrase to open them.</p>
        </ConfirmDialog>
      )}
      {asking === "delete-plain" && (
        <ConfirmDialog
          title="Delete unencrypted copies?"
          confirmLabel="Delete copies"
          busy={busy}
          error={error}
          onConfirm={() => void deletePlain()}
          onClose={() => setAsking(null)}
        >
          <p>
            This deletes the unencrypted copies Chavanni made in this folder, including older months
            that have no encrypted copy. It can&apos;t be undone.
          </p>
          <p>
            Encrypted copies and backups on this computer stay. A cloud drive may keep deleted files
            in its own trash or history.
          </p>
        </ConfirmDialog>
      )}
    </section>
  );
};
