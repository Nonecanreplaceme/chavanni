import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../api/schema";
import { useAllEvents } from "./useAllEvents";

type RecentEventDto = components["schemas"]["RecentEventDto"];

const rows = (...ids: number[]) => ids.map((id) => ({ id }) as RecentEventDto);
const answer = (list: RecentEventDto[]) => new Response(JSON.stringify(list), { status: 200 });

afterEach(() => vi.unstubAllGlobals());

describe("useAllEvents", () => {
  it("loads every row only when the list is opened, and keeps them during a refresh", async () => {
    const fetchMock = vi.fn(async (_url: string) => answer(rows(3, 2, 1)));
    vi.stubGlobal("fetch", fetchMock);
    const start = { events: rows(3), total: 3, wanted: false, panId: "p1", bucket: "all" };
    const { result, rerender } = renderHook((props) => useAllEvents(props), {
      initialProps: start,
    });
    expect(result.current.events).toHaveLength(1);
    expect(fetchMock).not.toHaveBeenCalled();

    rerender({ ...start, wanted: true });
    await waitFor(() => expect(result.current.events).toHaveLength(3));
    expect(fetchMock.mock.calls[0][0]).toContain("pan_id=p1");

    // After an edit the page has new newest rows; the list must not shrink to them meanwhile.
    let finish: (res: Response) => void = () => undefined;
    fetchMock.mockImplementationOnce(() => new Promise((resolve) => (finish = resolve)));
    const edited = { ...start, events: rows(4), total: 4, wanted: true };
    rerender(edited);
    expect(result.current.events.map((e) => e.id)).toEqual([3, 2, 1]);
    await act(async () => finish(answer(rows(4, 3, 2, 1))));
    await waitFor(() => expect(result.current.events).toHaveLength(4));

    // Another person's rows are never shown under this person's name.
    fetchMock.mockImplementationOnce(() => new Promise(() => undefined));
    rerender({ ...edited, events: rows(9), panId: "p2" });
    expect(result.current.events.map((e) => e.id)).toEqual([9]);
  });

  it("says why the rest is missing and gets it on retry", async () => {
    const fetchMock = vi.fn(async () => answer(rows(2, 1)));
    fetchMock.mockRejectedValueOnce(new TypeError("offline"));
    vi.stubGlobal("fetch", fetchMock);
    const props = { events: rows(2), total: 2, wanted: true, panId: "", bucket: "all" };
    const { result } = renderHook(() => useAllEvents(props));
    await waitFor(() => expect(result.current.error).toMatch(/can't be reached/));
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.events).toHaveLength(2));
    expect(result.current.error).toBeNull();
  });
});
