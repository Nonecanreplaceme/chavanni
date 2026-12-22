import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { FullBackupCard } from "./FullBackupCard";

describe("FullBackupCard", () => {
  it("hides CLI backup/restore snippets in start mode and keeps them in web mode", () => {
    const { rerender } = render(<FullBackupCard summary={null} launchMode="start" />);

    expect(screen.queryByText(/uv run chavanni backup-encrypted/i)).toBeNull();
    expect(screen.queryByText(/uv run chavanni restore/i)).toBeNull();
    expect(screen.queryByText(/uv run chavanni auth create-session/i)).toBeNull();

    rerender(<FullBackupCard summary={null} launchMode="web" />);

    expect(screen.getByText(/uv run chavanni backup-encrypted/i)).toBeTruthy();
    expect(screen.getByText(/uv run chavanni restore/i)).toBeTruthy();
    expect(screen.getByText(/uv run chavanni auth create-session/i)).toBeTruthy();
  });

  it("disables encrypted upload restore in sample mode and opens confirm dialog when valid", () => {
    const { rerender } = render(<FullBackupCard summary={null} sampleMode={true} launchMode="web" />);

    const restoreBtn = screen.getByRole("button", {
      name: /Restore from encrypted backup/i,
    }) as HTMLButtonElement;
    expect(restoreBtn.disabled).toBe(true);

    rerender(<FullBackupCard summary={null} sampleMode={false} launchMode="web" />);

    const fileInput = screen.getByLabelText(/Encrypted backup file/i) as HTMLInputElement;
    const passInput = screen.getByLabelText(/Backup passphrase/i) as HTMLInputElement;
    const fakeFile = new File(["dummy"], "backup.chavanni-backup", {
      type: "application/octet-stream",
    });
    fireEvent.change(fileInput, { target: { files: [fakeFile] } });
    fireEvent.change(passInput, { target: { value: "correct-horse-battery-staple" } });
    fireEvent.click(screen.getByRole("button", { name: /Restore from encrypted backup/i }));

    expect(screen.getByRole("dialog")).toBeTruthy();
    const confirmBtn = screen.getByRole("button", { name: /Restore backup/i }) as HTMLButtonElement;
    expect(confirmBtn.disabled).toBe(true);

    fireEvent.click(screen.getByRole("checkbox"));
    expect(confirmBtn.disabled).toBe(false);
  });
});
