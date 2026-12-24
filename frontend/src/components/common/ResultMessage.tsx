import { X } from "lucide-react";
import React from "react";

const TONES = {
  success: "border-[var(--cv-gain)] bg-[var(--cv-gain-soft)] text-[var(--cv-gain)]",
  error: "border-[var(--cv-error)] bg-[var(--cv-error-soft)] text-[var(--cv-error)]",
};

/**
 * What an action did. It is first on its page but sticks below the top bar, so it can also be seen
 * after pressing a button far down the page.
 */
export const ResultMessage: React.FC<{
  tone: keyof typeof TONES;
  onDismiss: () => void;
  children: React.ReactNode;
}> = ({ tone, onDismiss, children }) => (
  <div
    role={tone === "error" ? "alert" : "status"}
    className={`cv-below-top-bar p-2.5 rounded-[2px] border text-[13px] flex items-start justify-between gap-2 ${TONES[tone]}`}
  >
    <span className="min-w-0 break-words">{children}</span>
    <button type="button" aria-label="Dismiss message" onClick={onDismiss} className="shrink-0 p-0.5">
      <X className="w-4 h-4" aria-hidden="true" />
    </button>
  </div>
);
