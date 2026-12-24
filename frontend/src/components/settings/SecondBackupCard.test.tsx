import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { SecondBackupCard } from "./SecondBackupCard";

type Summary = components["schemas"]["SettingsSummaryResponse"];

it("lets a restored computer take over the folder that is already set", async () => {
  const onUpdatePreferences = vi.fn().mockResolvedValue({});
  const summary = {
    preferences: { backup_second_dir: "/media/drive" },
    second_backup: {
      configured_path: "/media/drive",
      available: false,
      status: "unavailable",
      error: "/media/drive belongs to another Chavanni installation.",
      stale: false,
      limit_days: 7,
      encrypted: false,
      latest_encrypted: false,
      plain_copies: false,
      other_installation: true,
    },
  } as unknown as Summary;
  render(
    <SecondBackupCard summary={summary} onUpdatePreferences={onUpdatePreferences} onChanged={vi.fn()} />
  );
  fireEvent.click(screen.getByRole("button", { name: "Use this folder for this installation" }));
  await waitFor(() =>
    expect(onUpdatePreferences).toHaveBeenCalledWith({ backup_second_dir: "/media/drive" }, true)
  );
});
