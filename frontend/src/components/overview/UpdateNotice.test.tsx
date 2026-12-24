import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UpdateNotice } from "./UpdateNotice";

const MAC = {
  version: "9.8.7",
  kind: "mac",
  download_url: "https://example.com/Chavanni.dmg",
  commands: [],
  release_url: "https://example.com/release",
  guide_url: "https://example.com/guide",
};
const DOCKER = {
  ...MAC,
  kind: "docker",
  download_url: null,
  commands: ["docker compose pull", "docker compose up -d"],
};

function answer(...bodies: object[]) {
  const mock = vi.fn();
  for (const body of bodies) {
    mock.mockResolvedValueOnce(new Response(JSON.stringify({ current_version: "0.5.0", checking: false, update: null, ...body })));
  }
  vi.stubGlobal("fetch", mock);
  return mock;
}

beforeEach(() => localStorage.clear());
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("UpdateNotice", () => {
  it("shows nothing when there is no update", async () => {
    const mock = answer({});
    const { container } = render(<UpdateNotice />);
    await waitFor(() => expect(mock).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });

  it("sends the Mac app to its menu, with the download as the other way", async () => {
    answer({ update: MAC });
    render(<UpdateNotice />);
    fireEvent.click(await screen.findByRole("button", { name: "How to update" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("Update and restart");
    expect(within(dialog).getByRole("link", { name: /download/ }).getAttribute("href")).toBe(MAC.download_url);
  });

  it("gives the Linux app a download", async () => {
    answer({ update: { ...MAC, kind: "deb" } });
    render(<UpdateNotice />);
    fireEvent.click(await screen.findByRole("button", { name: "How to update" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("link", { name: /Download/ }).getAttribute("href")).toBe(MAC.download_url);
    expect(within(dialog).queryByLabelText("Update commands")).toBeNull();
  });

  it("gives Docker the commands", async () => {
    answer({ update: DOCKER });
    render(<UpdateNotice />);
    fireEvent.click(await screen.findByRole("button", { name: "How to update" }));
    const commands = await screen.findByLabelText("Update commands");
    expect(commands.textContent).toBe("docker compose pull\ndocker compose up -d");
    expect(screen.queryByRole("link", { name: /Download/ })).toBeNull();
  });

  it("stays hidden after Later until a newer version is out", async () => {
    answer({ update: MAC }, { update: { ...MAC, version: "9.9.0" } });
    const first = render(<UpdateNotice />);
    fireEvent.click(await screen.findByRole("button", { name: "Later" }));
    expect(first.container.textContent).toBe("");
    first.unmount();
    render(<UpdateNotice />);
    expect(await screen.findByText(/9\.9\.0/)).toBeTruthy();
  });

  it("asks once more when a check is still running", async () => {
    vi.useFakeTimers();
    const mock = answer({ checking: true }, { update: MAC });
    render(<UpdateNotice />);
    await act(() => vi.advanceTimersByTimeAsync(11_000));
    expect(mock).toHaveBeenCalledTimes(2);
    expect(screen.getByText(/9\.8\.7/)).toBeTruthy();
  });
});
