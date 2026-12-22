import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { DatabaseBackupCard } from "./DatabaseBackupCard";

type SettingsSummaryResponse = components["schemas"]["SettingsSummaryResponse"];

const SAMPLE_TS = new Date(Date.UTC(2026, 0, 1, 0, 0)).toISOString();
const SAMPLE_DAILY_NAME = ["chavanni", "2026", "01", "01"].join("-") + ".db";

function makeSummary(overrides: Partial<SettingsSummaryResponse> = {}): SettingsSummaryResponse {
  return {
    db_path: "/data/chavanni.db",
    schema_version: 2,
    db_size_bytes: 24576,
    journal_mode: "wal",
    mcp_http_enabled: false,
    mcp_http_url: "http://localhost:8765/mcp",
    mcp_stdio_command: "uv run chavanni mcp",
    preferences: {},
    dismissed_notes_count: 0,
    backups: [
      {
        name: SAMPLE_DAILY_NAME,
        kind: "daily",
        size_bytes: 24576,
        modified_at: SAMPLE_TS,
        path: `/data/backups/daily/${SAMPLE_DAILY_NAME}`,
        restore_command: `uv run chavanni restore /data/backups/daily/${SAMPLE_DAILY_NAME}`,
        verified: true,
        is_bundle: false,
      },
      {
        name: "chavanni-pre-restore-20260101T000000-unverified.db",
        kind: "pre-restore",
        size_bytes: 4096,
        modified_at: SAMPLE_TS,
        path: "/data/backups/pre-restore/chavanni-pre-restore-20260101T000000-unverified.db",
        restore_command: null,
        verified: false,
        is_bundle: false,
      },
    ],
    scheduled_jobs: [],
    ignored_instruments: [],
    imports_path: "/data/imports",
    raw_statements_count: 0,
    raw_statements_size_bytes: 0,
    second_backup: null,
    ...overrides,
  };
}

describe("DatabaseBackupCard", () => {
  it("hides CLI restore commands in start mode and keeps them in web mode", () => {
    const { rerender } = render(
      <DatabaseBackupCard
        summary={makeSummary()}
        launchMode="start"
        onRunBackup={vi.fn().mockResolvedValue(undefined)}
      />
    );

    expect(screen.queryByText(/Copy restore command/i)).toBeNull();
    expect(screen.queryByText(/uv run chavanni restore/i)).toBeNull();
    expect(screen.getByRole("button", { name: `Restore ${SAMPLE_DAILY_NAME}` })).toBeTruthy();

    rerender(
      <DatabaseBackupCard
        summary={makeSummary()}
        launchMode="web"
        onRunBackup={vi.fn().mockResolvedValue(undefined)}
      />
    );

    expect(screen.getByText(/Copy restore command/i)).toBeTruthy();
    expect(screen.getByText(/uv run chavanni restore/i)).toBeTruthy();
  });

  it("disables restore controls in sample mode and requires checkbox confirmation in dialog", () => {
    const { rerender } = render(
      <DatabaseBackupCard
        summary={makeSummary()}
        sampleMode={true}
        launchMode="web"
        onRunBackup={vi.fn().mockResolvedValue(undefined)}
      />
    );

    const sampleBtn = screen.getByRole("button", { name: `Restore ${SAMPLE_DAILY_NAME}` });
    expect((sampleBtn as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/disabled in sample mode/i)).toBeTruthy();

    rerender(
      <DatabaseBackupCard
        summary={makeSummary()}
        sampleMode={false}
        launchMode="web"
        onRunBackup={vi.fn().mockResolvedValue(undefined)}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: `Restore ${SAMPLE_DAILY_NAME}` }));
    expect(screen.getByRole("dialog")).toBeTruthy();
    const confirmBtn = screen.getByRole("button", { name: /Restore backup/i }) as HTMLButtonElement;
    expect(confirmBtn.disabled).toBe(true);

    const checkbox = screen.getByRole("checkbox");
    fireEvent.click(checkbox);
    expect(confirmBtn.disabled).toBe(false);

    // Pressing Escape closes the dialog via useFocusTrap
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
