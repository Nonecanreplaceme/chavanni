import React, { useEffect } from "react";

/**
 * Hides the app when the session has ended and shows sign-in above it.
 *
 * The pages stay mounted, so a half-filled form is still there after signing in. `inert` and
 * `visibility: hidden` run no effects and keep the scroll position; React's own hiding would run
 * every effect again, and several forms reset their fields in one.
 */
export const SessionEnded: React.FC<{
  /** The sign-in screen, or null while the session is fine. */
  signIn: React.ReactNode | null;
  children: React.ReactNode;
}> = ({ signIn, children }) => {
  const ended = signIn !== null;
  useEffect(() => {
    if (!ended) return;
    // The hidden pages listen for keys on the window: Escape would close the panel with the draft.
    const stop = (e: KeyboardEvent) => e.stopPropagation();
    document.addEventListener("keydown", stop);
    return () => document.removeEventListener("keydown", stop);
  }, [ended]);
  return (
    <>
      <div inert={ended} aria-hidden={ended || undefined} className={ended ? "invisible" : undefined}>
        {children}
      </div>
      {ended && (
        <div className="fixed inset-0 z-(--z-dialog) overflow-y-auto bg-surface">{signIn}</div>
      )}
    </>
  );
};
