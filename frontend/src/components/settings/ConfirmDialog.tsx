import { AlertTriangle } from "lucide-react";
import React, { useId, useRef } from "react";
import { useFocusTrap } from "../../hooks/useFocusTrap";

export interface ConfirmDialogProps {
  title: string;
  confirmLabel: string;
  busy: boolean;
  error: string | null;
  onConfirm: () => void;
  onClose: () => void;
  children: React.ReactNode;
}

/** Asks before an action that can't be undone. Render it only while it is open. */
export const ConfirmDialog: React.FC<ConfirmDialogProps> = ({
  title,
  confirmLabel,
  busy,
  error,
  onConfirm,
  onClose,
  children,
}) => {
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const titleId = useId();
  const descId = useId();
  const close = () => {
    if (!busy) onClose();
  };
  useFocusTrap(true, dialogRef, close, { initialFocusRef: cancelRef });

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div
        ref={dialogRef}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descId}
        tabIndex={-1}
        className="w-full max-w-lg max-h-full overflow-y-auto rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface-raised)] p-5 shadow-xl space-y-4 text-[13px] text-[var(--cv-ink)] focus:outline-none"
      >
        <div className="flex items-start gap-2.5">
          <AlertTriangle
            className="w-5 h-5 shrink-0 mt-0.5 text-[var(--cv-warning)]"
            aria-hidden="true"
          />
          <h2 id={titleId} className="text-[16px] font-semibold leading-snug">
            {title}
          </h2>
        </div>
        <div id={descId} className="space-y-2 text-[12.5px] leading-relaxed">
          {children}
        </div>
        {error && (
          <div
            role="alert"
            className="rounded-[2px] border border-[var(--cv-error)]/60 bg-[var(--cv-error-soft)] px-3 py-2 text-[12px] text-[var(--cv-error)] break-words"
          >
            {error}
          </div>
        )}
        <div className="flex flex-wrap items-center justify-end gap-2">
          <button
            ref={cancelRef}
            type="button"
            disabled={busy}
            onClick={onClose}
            className="px-3 py-1.5 rounded-[2px] border border-[var(--cv-rule-strong)] bg-[var(--cv-surface)] text-[12.5px] font-semibold hover:border-[var(--cv-accent)] disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onConfirm}
            className="px-3.5 py-1.5 rounded-[2px] bg-[var(--cv-accent)] hover:bg-[var(--cv-accent-hover)] text-[var(--cv-accent-ink)] text-[12.5px] font-semibold disabled:opacity-50"
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
};
