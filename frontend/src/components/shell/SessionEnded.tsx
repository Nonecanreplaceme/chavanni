import React, { useEffect, useLayoutEffect, useRef } from "react";
import { createPortal } from "react-dom";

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
  const screenRef = useRef<HTMLDivElement>(null);
  // Open dialogs and menus sit beside the app in the body, and an open dialog makes the app inert.
  // So the sign-in screen sits there too, and everything that was there before it is hidden. The
  // theme menu of the sign-in screen comes later and stays usable.
  useLayoutEffect(() => {
    if (!ended) return;
    const hidden = Array.from(document.body.children)
      // Lime keeps one element for all its dialogs and menus.
      .flatMap((el) => (el.matches("[data-lime-portal]") ? Array.from(el.children) : [el]))
      .filter((el): el is HTMLElement => el instanceof HTMLElement && el !== screenRef.current)
      .map((el) => ({ el, inert: el.inert, visibility: el.style.visibility }));
    for (const { el } of hidden) {
      el.inert = true;
      el.style.visibility = "hidden";
    }
    return () => {
      for (const { el, inert, visibility } of hidden) {
        el.inert = inert;
        el.style.visibility = visibility;
      }
    };
  }, [ended]);
  useEffect(() => {
    if (!ended) return;
    // The hidden pages listen for keys on the window: Escape would close the panel with the draft.
    const stop = (e: KeyboardEvent) => e.stopPropagation();
    document.addEventListener("keydown", stop);
    return () => document.removeEventListener("keydown", stop);
  }, [ended]);
  return (
    <>
      {children}
      {ended &&
        createPortal(
          <div
            ref={screenRef}
            className="pointer-events-auto fixed inset-0 z-(--z-dialog) overflow-y-auto bg-surface"
          >
            {signIn}
          </div>,
          document.body
        )}
    </>
  );
};
