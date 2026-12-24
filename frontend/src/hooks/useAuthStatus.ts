import { useCallback, useEffect, useRef, useState } from "react";
import type { components } from "../api/schema";
import { apiJson } from "../lib/api";

type AuthStatusResponse = components["schemas"]["AuthStatusResponse"];

/** Loads `/api/auth/status` and exposes a way to reload it after login/logout. */
export function useAuthStatus(
  setBannerError: (message: string | null) => void,
  signIn: Promise<string | null> | null = null
) {
  const [auth, setAuth] = useState<AuthStatusResponse | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);

  const [signInError, setSignInError] = useState<string | null>(null);
  const linkRef = useRef(signIn);

  const loadAuth = useCallback(async () => {
    setAuthError(null);
    try {
      // A sign-in link has to finish first, so the status is the one after it.
      const linkError = linkRef.current ? await linkRef.current : null;
      linkRef.current = null;
      setSignInError(linkError);
      const res = await apiJson<AuthStatusResponse>("/api/auth/status");
      setAuth(res);
    } catch (err) {
      const message =
        err instanceof Error && err.message ? err.message : "Chavanni can't be reached.";
      setAuthError(message);
      setBannerError(null);
    }
  }, [setBannerError]);

  useEffect(() => {
    void loadAuth();
  }, [loadAuth]);

  return { auth, setAuth, authError, signInError, loadAuth };
}
