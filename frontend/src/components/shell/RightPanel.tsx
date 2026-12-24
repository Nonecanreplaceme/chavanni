import { X } from "../ui/icons";
import React, { useEffect, useRef, useState } from "react";
import { useFocusTrap } from "../../hooks/useFocusTrap";
import { Button, IconButton } from "../ui";

// The width from which the classes below dock the panel (`min-[1440px]:`).
const NON_MODAL_QUERY = "(min-width: 1440px)";

function useNonModalWidth(): boolean {
  const [matches, setMatches] = useState(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
    return window.matchMedia(NON_MODAL_QUERY).matches;
  });
  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia(NON_MODAL_QUERY);
    const update = () => setMatches(mq.matches);
    update();
    mq.addEventListener?.("change", update);
    return () => mq.removeEventListener?.("change", update);
  }, []);
  return matches;
}

const TYPED_FIELDS =
  'form textarea, form input:not([type="search"]):not([type="checkbox"]):not([type="radio"])';

let askBeforeLeaving: {
  wouldAsk: () => boolean;
  ask: (leave: () => void) => void;
} | null = null;

/** Do something that closes the open panel, after asking if text typed in it would be lost. */
export function leavePanel(leave: () => void): void {
  if (askBeforeLeaving) askBeforeLeaving.ask(leave);
  else leave();
}

/** Whether `leavePanel` would ask first. */
export function panelHasTypedText(): boolean {
  return askBeforeLeaving?.wouldAsk() ?? false;
}

export interface RightPanelProps {
  open: boolean;
  title: string;
  subtitle?: string;
  onClose: () => void;
  returnFocusKey?: unknown;
  children: React.ReactNode;
}

export const RightPanel: React.FC<RightPanelProps> = ({
  open,
  title,
  subtitle,
  onClose,
  returnFocusKey,
  children,
}) => {
  const panelRef = useRef<HTMLElement | null>(null);
  const nonModal = useNonModalWidth();
  const keepEditingRef = useRef<HTMLButtonElement | null>(null);
  // What each field held when it was first used. A saved form is gone, so its fields don't count.
  const startValues = useRef(new Map<HTMLInputElement | HTMLTextAreaElement, string>());
  const lastField = useRef<HTMLElement | null>(null);
  const [leaving, setLeaving] = useState<{ leave: () => void } | null>(null);

  const hasTyped = () =>
    [...startValues.current].some(
      ([field, start]) => field.isConnected && field.value !== start
    );
  const askThen = (leave: () => void) => {
    if (hasTyped()) setLeaving({ leave });
    else leave();
  };
  const keepEditing = () => {
    setLeaving(null);
    if (lastField.current?.isConnected) lastField.current.focus();
    else panelRef.current?.focus();
  };
  const requestClose = () => (leaving ? keepEditing() : askThen(onClose));
  useFocusTrap(open, panelRef, requestClose, { nonModal, returnFocusKey });

  const askThenRef = useRef(askThen);
  askThenRef.current = askThen;
  useEffect(() => {
    if (!open) return;
    const ask = { wouldAsk: hasTyped, ask: (leave: () => void) => askThenRef.current(leave) };
    askBeforeLeaving = ask;
    return () => {
      if (askBeforeLeaving === ask) askBeforeLeaving = null;
      startValues.current.clear();
      setLeaving(null);
    };
  }, [open]);
  useEffect(() => {
    if (leaving) keepEditingRef.current?.focus();
  }, [leaving]);

  if (!open) return null;

  return (
    <>
      {/* Translucent click-outside backdrop in overlay mode (<1440px) */}
      <div
        aria-hidden="true"
        onClick={requestClose}
        className="fixed inset-0 top-header z-(--z-scrim) bg-scrim min-[1440px]:hidden"
      />
      <aside
        ref={panelRef}
        aria-label={title}
        tabIndex={-1}
        onFocusCapture={(e) => {
          const field = e.target as HTMLElement;
          if (!field.matches(TYPED_FIELDS)) return;
          const input = field as HTMLInputElement | HTMLTextAreaElement;
          lastField.current = input;
          if (!startValues.current.has(input)) startValues.current.set(input, input.value);
        }}
        className="cv-panel-slide fixed top-header bottom-0 right-0 z-(--z-panel) w-full sm:w-[448px] min-[1440px]:sticky min-[1440px]:top-[var(--cv-top-bar,53px)] min-[1440px]:h-[calc(100vh-var(--cv-top-bar,53px))] min-[1440px]:z-auto min-[1440px]:shrink-0 bg-surface-raised border-l border-rule-strong shadow-raised flex flex-col outline-none"
      >
        <div className="flex items-start justify-between gap-3 px-4 py-3.5 border-b border-rule bg-surface/50 shrink-0">
          <div className="min-w-0">
            <h2 className="text-lg font-semibold leading-snug text-ink truncate">
              {title}
            </h2>
            {subtitle && (
              <p className="text-xs font-mono-code text-ink-muted mt-0.5 truncate">
                {subtitle}
              </p>
            )}
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            <span className="hidden sm:inline-flex">
              <kbd className="cv-kbd">Esc</kbd>
            </span>
            <IconButton label="Close panel" variant="secondary" size="sm" onClick={requestClose}>
              <X />
            </IconButton>
          </div>
        </div>
        {leaving && (
          <div
            role="alertdialog"
            aria-label="Close without saving?"
            className="px-4 py-3 border-b border-warning bg-warning-soft space-y-2 text-sm shrink-0"
          >
            <p>
              <strong>Close without saving?</strong> What you typed will be lost.
            </p>
            <div className="flex flex-wrap gap-2">
              <Button ref={keepEditingRef} size="sm" variant="primary" onClick={keepEditing}>
                Keep editing
              </Button>
              <Button
                size="sm"
                onClick={() => {
                  setLeaving(null);
                  startValues.current.clear();
                  leaving.leave();
                }}
              >
                Discard
              </Button>
            </div>
          </div>
        )}
        <div className="flex-1 overflow-y-auto scroll-pb-20 p-4">{children}</div>
      </aside>
    </>
  );
};
