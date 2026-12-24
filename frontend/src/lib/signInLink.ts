import { apiJson } from "./api";

const SIGN_IN_HASH = /^#sign-in=([\w-]+)$/;

/** The one-time code in a link that `chavanni auth create-session` printed. */
export function signInCode(hash: string): string | null {
  return SIGN_IN_HASH.exec(hash)?.[1] ?? null;
}

/** Signs in with the code. Returns why it didn't work, or null. */
export async function signInWithCode(code: string): Promise<string | null> {
  try {
    await apiJson("/api/auth/sign-in-link", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
    });
    return null;
  } catch (err) {
    return err instanceof Error && err.message ? err.message : "The sign-in link didn't work.";
  }
}
