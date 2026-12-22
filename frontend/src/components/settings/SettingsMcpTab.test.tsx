import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SettingsMcpTab } from "./SettingsMcpTab";

describe("SettingsMcpTab", () => {
  it("supports permission presets, privacy warning, 4-state status, and Pause/Resume controls", async () => {
    const onCreate = vi.fn().mockResolvedValue({
      id: 10,
      label: "Claude",
      token_prefix: "chv_12345678",
      token: "chv_12345678_secret",
      expires_at: null,
      permissions: ["read", "submit", "propose"],
      allowed_pans: null,
    });
    const onPause = vi.fn().mockResolvedValue(undefined);
    const onResume = vi.fn().mockResolvedValue(undefined);
    const onRevoke = vi.fn().mockResolvedValue(undefined);

    render(
      <SettingsMcpTab
        summary={null}
        mcpTokens={[
          {
            id: 1,
            label: "Active Agent",
            token_prefix: "chv_active01",
            created_at: new Date(2026, 0, 1).toISOString(),
            last_used_at: null,
            revoked_at: null,
            paused_at: null,
            expires_at: null,
            expired: false,
            permissions: ["read", "submit", "propose"],
            allowed_pans: null,
          },
          {
            id: 2,
            label: "Paused Agent",
            token_prefix: "chv_paused02",
            created_at: new Date(2026, 0, 1).toISOString(),
            last_used_at: null,
            revoked_at: null,
            paused_at: new Date(2026, 0, 2).toISOString(),
            expires_at: null,
            expired: false,
            permissions: ["submit"],
            allowed_pans: null,
          },
          {
            id: 3,
            label: "Expired Token",
            token_prefix: "chv_expire03",
            created_at: new Date(2025, 0, 1).toISOString(),
            last_used_at: null,
            revoked_at: null,
            paused_at: null,
            expires_at: new Date(2025, 1, 1).toISOString(),
            expired: true,
            permissions: ["read"],
            allowed_pans: null,
          },
          {
            id: 4,
            label: "Revoked Token",
            token_prefix: "chv_revoke04",
            created_at: new Date(2025, 0, 1).toISOString(),
            last_used_at: null,
            revoked_at: new Date(2025, 0, 5).toISOString(),
            paused_at: null,
            expires_at: null,
            expired: false,
            permissions: ["read"],
            allowed_pans: null,
          },
        ]}
        pans={[]}
        tokenLabel="Claude"
        setTokenLabel={vi.fn()}
        createdToken={null}
        setCreatedToken={vi.fn()}
        tokenExpiry="90"
        setTokenExpiry={vi.fn()}
        tokenPanIds={[]}
        setTokenPanIds={vi.fn()}
        confirmRevokeId={null}
        setConfirmRevokeId={vi.fn()}
        copiedKey={null}
        copyFailedKey={null}
        copyText={vi.fn()}
        httpConfigSnippet="{}"
        stdioConfigSnippet="{}"
        onCreateMcpToken={onCreate}
        onPauseMcpToken={onPause}
        onResumeMcpToken={onResume}
        onRevokeMcpToken={onRevoke}
        onUpdatePreferences={vi.fn()}
        setErrMsg={vi.fn()}
        setStatusMsg={vi.fn()}
      />
    );

    expect(screen.getByText(/Privacy note:/)).toBeTruthy();
    expect(screen.getByText("Active")).toBeTruthy();
    expect(screen.getByText("Paused")).toBeTruthy();
    expect(screen.getByText("Expired")).toBeTruthy();
    expect(screen.getByText("Revoked")).toBeTruthy();

    // Select AI agent preset and submit
    fireEvent.click(screen.getByLabelText(/AI agent/));
    fireEvent.click(screen.getByRole("button", { name: "Create token" }));
    await waitFor(() => {
      expect(onCreate).toHaveBeenCalledWith("Claude", 90, null, "ai_agent");
    });

    // Pause active token and resume paused token
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    await waitFor(() => expect(onPause).toHaveBeenCalledWith(1));

    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(onResume).toHaveBeenCalledWith(2));
  });
});
