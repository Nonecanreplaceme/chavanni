import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../api/schema";
import { ApiError } from "../lib/api";
import { useLedgerData } from "./useLedgerData";

const apiJsonMock = vi.hoisted(() => vi.fn());
vi.mock("../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../lib/api")>("../lib/api");
  return { ...actual, apiJson: apiJsonMock };
});

type Auth = components["schemas"]["AuthStatusResponse"];

const TEST_FY = ["2025", "26"].join("-");
const OLD_FY = ["1999", "00"].join("-");

const auth: Auth = {
  authenticated: true,
  scope: "full",
  data_mode: "real",
} as unknown as Auth;

const holding = (id: number, name: string) => ({
  instrument_id: id,
  name,
  units: "1",
  bucket: "stocks",
});

const params = (overrides: Partial<Parameters<typeof useLedgerData>[0]> = {}) => ({
  auth,
  tab: "holdings" as const,
  selectedPan: "",
  selectedBucket: "all",
  selectedPeriod: "1Y",
  selectedFy: TEST_FY,
  setSelectedFy: vi.fn(),
  setBannerError: vi.fn(),
  ...overrides,
});

const deferred = <T,>() => {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
};

function mockResponses(overrides: { holdings?: (url: string) => Promise<unknown> } = {}) {
  const requests: string[] = [];
  apiJsonMock.mockImplementation(async (url: string) => {
    requests.push(url);
    if (url === "/api/meta") {
      return {
        current_fy: TEST_FY,
        pans: [{ pan: "AAAAA1111A", pan_id: "p000000000001", label: "Me" }],
        accounts: [],
      };
    }
    if (url.startsWith("/api/data-health")) return { scope: "Family" };
    if (url.startsWith("/api/holdings/summary")) return {};
    if (url.startsWith("/api/holdings")) {
      if (overrides.holdings) return overrides.holdings(url);
      return url.includes("bucket=stocks")
        ? [holding(2, "Stock")]
        : [holding(1, "Fund"), holding(2, "Stock")];
    }
    if (url.startsWith("/api/lots")) return [];
    if (url.startsWith("/api/events")) return [];
    if (url.startsWith("/api/unmatched-sales")) return [];
    if (url.startsWith("/api/overview")) return { net_worth: "1" };
    if (url === "/api/imports") return [];
    if (url === "/api/jobs") return [];
    if (url === "/api/settings/summary") return {};
    throw new Error(`Unhandled ${url}`);
  });
  return requests;
}

beforeEach(() => {
  apiJsonMock.mockReset();
});

describe("useLedgerData scoped cache", () => {
  it("returns to a previously loaded scope without another request or stale flash", async () => {
    const requests = mockResponses();
    const snapshots: Array<{
      bucket: string;
      names: string[];
      stale: boolean;
      scope: string | null;
    }> = [];
    const { result, rerender } = renderHook(
      (props) => {
        const value = useLedgerData(props);
        snapshots.push({
          bucket: props.selectedBucket,
          names: value.holdings.map((h) => h.name),
          stale: value.tabDataStaleForChoice,
          scope: value.loadedScope,
        });
        return value;
      },
      { initialProps: params() }
    );
    await waitFor(() => expect(result.current.holdings).toHaveLength(2));
    const allRequests = () =>
      requests.filter((url) => url.startsWith("/api/holdings?")).length;
    const afterAll = allRequests();

    rerender(params({ selectedBucket: "stocks" }));
    await waitFor(() => expect(result.current.holdings).toHaveLength(1));
    expect(result.current.tabDataStaleForChoice).toBe(false);

    const beforeReturn = snapshots.length;
    rerender(params({ selectedBucket: "all" }));
    // The very first render after choosing All already has its cached figures and no stale flag.
    expect(snapshots[beforeReturn]).toMatchObject({
      bucket: "all",
      names: ["Fund", "Stock"],
      stale: false,
      scope: "",
    });
    await waitFor(() => expect(result.current.holdings).toHaveLength(2));
    expect(allRequests()).toBe(afterAll + 1);
    expect(result.current.tabDataStaleForChoice).toBe(false);
  });

  it("keeps showing cached data while revalidating after a write", async () => {
    const next = deferred<unknown[]>();
    let first = true;
    const requests = mockResponses({
      holdings: async () => {
        if (first) {
          first = false;
          return [holding(1, "Fund"), holding(2, "Stock")];
        }
        return next.promise;
      },
    });
    const { result } = renderHook((props) => useLedgerData(props), {
      initialProps: params(),
    });
    await waitFor(() => expect(result.current.holdings).toHaveLength(2));

    let refresh!: Promise<void>;
    act(() => {
      refresh = result.current.refreshData();
    });
    await waitFor(() =>
      expect(requests.filter((url) => url.startsWith("/api/holdings?")).length).toBe(2)
    );
    expect(result.current.holdings).toHaveLength(2);
    expect(result.current.tabDataStaleForChoice).toBe(false);
    expect(result.current.tabLoading).toBe(true);

    await act(async () => {
      next.resolve([holding(3, "Updated")]);
      await refresh;
    });
    expect(result.current.holdings.map((h) => h.name)).toEqual(["Updated"]);
    expect(result.current.tabLoading).toBe(false);
  });

  it("ignores a late response for a scope that is no longer selected", async () => {
    const stocks = deferred<unknown[]>();
    const requests = mockResponses({
      holdings: async (url) =>
        url.includes("bucket=stocks")
          ? stocks.promise
          : [holding(1, "Fund"), holding(2, "Stock")],
    });
    const { result, rerender } = renderHook((props) => useLedgerData(props), {
      initialProps: params(),
    });
    await waitFor(() => expect(result.current.holdings).toHaveLength(2));

    rerender(params({ selectedBucket: "stocks" }));
    await waitFor(() =>
      expect(requests.filter((url) => url.startsWith("/api/holdings?")).length).toBe(2)
    );
    rerender(params({ selectedBucket: "all" }));
    await act(async () => {
      stocks.resolve([holding(2, "Stock")]);
      await Promise.resolve();
    });
    expect(result.current.holdings.map((h) => h.name)).toEqual(["Fund", "Stock"]);
    expect(result.current.loadedScope).toBe("");
  });

  it("clears cached scopes on resetData and on a data-mode change", async () => {
    const requests = mockResponses();
    const { result, rerender } = renderHook((props) => useLedgerData(props), {
      initialProps: params(),
    });
    await waitFor(() => expect(result.current.holdings).toHaveLength(2));
    const allCount = () => requests.filter((url) => url === "/api/holdings?").length;
    expect(allCount()).toBe(1);

    act(() => result.current.resetData());
    rerender(params({ selectedBucket: "stocks" }));
    await waitFor(() => expect(result.current.holdings).toHaveLength(1));
    rerender(params({ selectedBucket: "all" }));
    await waitFor(() => expect(result.current.holdings).toHaveLength(2));
    expect(allCount()).toBe(2);

    rerender(params({ auth: { ...auth, data_mode: "sample" } as Auth }));
    await waitFor(() => expect(result.current.holdings).toHaveLength(2));
    expect(allCount()).toBe(3);
    // Returning to real must refetch because the data-mode switch cleared the cache.
    rerender(params());
    await waitFor(() => expect(result.current.holdings).toHaveLength(2));
    expect(allCount()).toBe(4);
  });
  it("resets displayed data when the data mode changes", async () => {
    let mode: "real" | "sample" = "real";
    const sample = deferred<unknown[]>();
    apiJsonMock.mockImplementation(async (url: string) => {
      if (url === "/api/meta") return { current_fy: TEST_FY, pans: [], accounts: [] };
      if (url.startsWith("/api/data-health")) return { scope: "Family" };
      if (url.startsWith("/api/holdings/summary")) return {};
      if (url.startsWith("/api/holdings")) {
        if (mode === "sample") return sample.promise;
        return [holding(1, "Real Fund")];
      }
      if (url.startsWith("/api/lots")) return [];
      if (url.startsWith("/api/events")) return [];
      if (url.startsWith("/api/unmatched-sales")) return [];
      throw new Error(`Unhandled ${url}`);
    });
    const { result, rerender } = renderHook((props) => useLedgerData(props), {
      initialProps: params(),
    });
    await waitFor(() => expect(result.current.holdings.map((h) => h.name)).toEqual(["Real Fund"]));

    mode = "sample";
    rerender(params({ auth: { ...auth, data_mode: "sample" } as Auth }));
    await waitFor(() => expect(result.current.holdings).toHaveLength(0));
    await act(async () => {
      sample.resolve([holding(9, "Sample Fund")]);
      await Promise.resolve();
    });
    await waitFor(() =>
      expect(result.current.holdings.map((h) => h.name)).toEqual(["Sample Fund"])
    );
  });

  it("applies an Inbox refresh even if the scope changed while it was in flight", async () => {
    const pending = deferred<unknown[]>();
    let importsCall = 0;
    apiJsonMock.mockImplementation(async (url: string) => {
      if (url === "/api/meta") return { current_fy: TEST_FY, pans: [], accounts: [] };
      if (url.startsWith("/api/data-health")) return { scope: "Family" };
      if (url === "/api/imports") {
        importsCall += 1;
        return importsCall === 1 ? [] : pending.promise;
      }
      if (url === "/api/jobs") return [];
      if (url === "/api/settings/summary") return {};
      throw new Error(`Unhandled ${url}`);
    });
    const { result, rerender } = renderHook((props) => useLedgerData(props), {
      initialProps: params({ tab: "inbox" }),
    });
    await waitFor(() => expect(result.current.loadedTabs.inbox).toBe(true));

    let refresh!: Promise<void>;
    act(() => {
      refresh = result.current.refreshData();
    });
    await waitFor(() => expect(importsCall).toBe(2));
    rerender(params({ tab: "inbox", selectedPan: "p000000000001" }));
    await act(async () => {
      pending.resolve([{ id: 7, filename: "new.csv" }]);
      await refresh;
    });
    await waitFor(() => expect(result.current.imports).toHaveLength(1));
  });
  it("prefetches sibling buckets in the background without touching loading or errors", async () => {
    const requests: string[] = [];
    apiJsonMock.mockImplementation(async (url: string) => {
      requests.push(url);
      if (url === "/api/meta") return { current_fy: TEST_FY, pans: [], accounts: [] };
      if (url.startsWith("/api/data-health")) return { scope: "Family" };
      if (url.startsWith("/api/holdings/summary")) return {};
      if (url.startsWith("/api/holdings")) {
        const bucket = new URLSearchParams(url.split("?")[1] || "").get("bucket") || "all";
        return [holding(1, `Fund-${bucket}`)];
      }
      if (url.startsWith("/api/lots")) return [];
      if (url.startsWith("/api/events")) return [];
      if (url.startsWith("/api/unmatched-sales")) return [];
      throw new Error(`Unhandled ${url}`);
    });
    const { result, rerender } = renderHook((props) => useLedgerData(props), {
      initialProps: params(),
    });
    await waitFor(() => expect(result.current.holdings).toHaveLength(1));
    await waitFor(
      () =>
        expect(
          requests.some((url) => url.startsWith("/api/holdings?") && url.includes("bucket=etfs"))
        ).toBe(true),
      { timeout: 2000 }
    );
    expect(result.current.tabLoading).toBe(false);
    expect(result.current.tabError).toBeNull();
    expect(requests.filter((url) => url === "/api/holdings?").length).toBe(1);

    const stocksHoldingRequests = () =>
      requests.filter(
        (url) => url.startsWith("/api/holdings?") && url.includes("bucket=stocks")
      ).length;
    const before = stocksHoldingRequests();
    rerender(params({ selectedBucket: "stocks" }));
    await waitFor(() =>
      expect(result.current.holdings.map((h) => h.name)).toEqual(["Fund-stocks"])
    );
    expect(stocksHoldingRequests()).toBe(before);
  });

  it("pauses prefetch after a 401 without showing an error", async () => {
    const requests: string[] = [];
    const setBannerError = vi.fn();
    apiJsonMock.mockImplementation(async (url: string) => {
      requests.push(url);
      if (url === "/api/meta") return { current_fy: TEST_FY, pans: [], accounts: [] };
      if (url.startsWith("/api/data-health")) return { scope: "Family" };
      if (url.startsWith("/api/holdings/summary")) return {};
      if (url.startsWith("/api/holdings")) {
        if (url.includes("bucket=")) throw new ApiError(401, "Session expired", null, null);
        return [holding(1, "Fund")];
      }
      if (url.startsWith("/api/lots")) return [];
      if (url.startsWith("/api/events")) return [];
      if (url.startsWith("/api/unmatched-sales")) return [];
      throw new Error(`Unhandled ${url}`);
    });
    const { result } = renderHook((props) => useLedgerData(props), {
      initialProps: params({ setBannerError }),
    });
    await waitFor(() => expect(result.current.holdings).toHaveLength(1));
    await waitFor(
      () => expect(requests.some((url) => url.includes("bucket="))).toBe(true),
      { timeout: 2000 }
    );
    await new Promise((resolve) => setTimeout(resolve, 250));
    const bucketUrls = requests.filter((url) => url.includes("bucket="));
    const buckets = new Set(
      bucketUrls.map((url) => new URLSearchParams(url.split("?")[1] || "").get("bucket"))
    );
    expect(buckets.size).toBe(1);
    expect(result.current.tabError).toBeNull();
    expect(setBannerError.mock.calls.every(([message]) => message === null)).toBe(true);
  });

  it("skips prefetch when the connection asks to save data", async () => {
    const requests: string[] = [];
    const original = Object.getOwnPropertyDescriptor(navigator, "connection");
    Object.defineProperty(navigator, "connection", {
      configurable: true,
      value: { saveData: true },
    });
    try {
      apiJsonMock.mockImplementation(async (url: string) => {
        requests.push(url);
        if (url === "/api/meta") return { current_fy: TEST_FY, pans: [], accounts: [] };
        if (url.startsWith("/api/data-health")) return { scope: "Family" };
        if (url.startsWith("/api/holdings/summary")) return {};
        if (url.startsWith("/api/holdings")) return [holding(1, "Fund")];
        if (url.startsWith("/api/lots")) return [];
        if (url.startsWith("/api/events")) return [];
        if (url.startsWith("/api/unmatched-sales")) return [];
        throw new Error(`Unhandled ${url}`);
      });
      const { result } = renderHook((props) => useLedgerData(props), {
        initialProps: params(),
      });
      await waitFor(() => expect(result.current.holdings).toHaveLength(1));
      await new Promise((resolve) => setTimeout(resolve, 300));
      expect(requests.some((url) => url.includes("bucket="))).toBe(false);
    } finally {
      if (original) Object.defineProperty(navigator, "connection", original);
      else delete (navigator as Navigator & { connection?: unknown }).connection;
    }
  });
  it("keys tax data by the FY resolved from meta, not the browser fallback", async () => {
    const incomeRequests: string[] = [];
    apiJsonMock.mockImplementation(async (url: string) => {
      if (url === "/api/meta") return { current_fy: OLD_FY, pans: [], accounts: [] };
      if (url.startsWith("/api/data-health")) return { scope: "Family" };
      if (url.startsWith("/api/income")) {
        incomeRequests.push(url);
        return { fy: OLD_FY };
      }
      if (url.startsWith("/api/tax-labels")) return { fy: OLD_FY, labels: [] };
      throw new Error(`Unhandled ${url}`);
    });
    const { result, rerender } = renderHook((props) => useLedgerData(props), {
      initialProps: params({ tab: "tax", selectedFy: "" }),
    });
    await waitFor(() => expect(result.current.loadedTabs.tax).toBe(true));
    expect(incomeRequests).toHaveLength(1);
    expect(incomeRequests[0]).toContain(`fy=${OLD_FY}`);

    rerender(params({ tab: "tax", selectedFy: TEST_FY }));
    await waitFor(() => expect(incomeRequests).toHaveLength(2));
    expect(incomeRequests[1]).toContain(`fy=${TEST_FY}`);
  });

  it("evicts old large cached scopes instead of growing without bound", async () => {
    const original = Object.getOwnPropertyDescriptor(navigator, "connection");
    Object.defineProperty(navigator, "connection", {
      configurable: true,
      value: { saveData: true },
    });
    try {
      const requests: string[] = [];
      const bigEvents = Array.from({ length: 2500 }, (_, i) => ({
        id: i,
        event_type: "BUY",
        trade_date: ["2025", "01", "01"].join("-"),
        instrument_name: "Fund",
        quantity: "1",
        price: "1",
        amount: "1",
        fees: "0",
      }));
      apiJsonMock.mockImplementation(async (url: string) => {
        requests.push(url);
        if (url === "/api/meta") return { current_fy: TEST_FY, pans: [], accounts: [] };
        if (url.startsWith("/api/data-health")) return { scope: "Family" };
        if (url.startsWith("/api/holdings/summary")) return {};
        if (url.startsWith("/api/holdings")) return [holding(1, "Fund")];
        if (url.startsWith("/api/lots")) return [];
        if (url.startsWith("/api/events")) return bigEvents;
        if (url.startsWith("/api/unmatched-sales")) return [];
        throw new Error(`Unhandled ${url}`);
      });
      const { result, rerender } = renderHook((props) => useLedgerData(props), {
        initialProps: params({ selectedBucket: "b0" }),
      });
      await waitFor(() => expect(result.current.loadedTabs.holdings).toBe(true));
      const b0Count = () =>
        requests.filter(
          (url) => url.startsWith("/api/holdings?") && url.includes("bucket=b0")
        ).length;
      expect(b0Count()).toBe(1);
      for (const bucket of ["b1", "b2"]) {
        rerender(params({ selectedBucket: bucket }));
        await waitFor(() => expect(result.current.loadedScope).toContain(`bucket=${bucket}`));
      }
      rerender(params({ selectedBucket: "b0" }));
      await waitFor(() => expect(b0Count()).toBe(2));
    } finally {
      if (original) Object.defineProperty(navigator, "connection", original);
      else delete (navigator as Navigator & { connection?: unknown }).connection;
    }
  });

  it("ignores an in-flight response that lands after resetData", async () => {
    const pending = deferred<unknown[]>();
    let holdingsCall = 0;
    apiJsonMock.mockImplementation(async (url: string) => {
      if (url === "/api/meta") return { current_fy: TEST_FY, pans: [], accounts: [] };
      if (url.startsWith("/api/data-health")) return { scope: "Family" };
      if (url.startsWith("/api/holdings/summary")) return {};
      if (url.startsWith("/api/holdings")) {
        holdingsCall += 1;
        if (holdingsCall === 1) return [holding(1, "Fund")];
        if (holdingsCall === 2) return pending.promise;
        return [];
      }
      if (url.startsWith("/api/lots")) return [];
      if (url.startsWith("/api/events")) return [];
      if (url.startsWith("/api/unmatched-sales")) return [];
      throw new Error(`Unhandled ${url}`);
    });
    const { result } = renderHook((props) => useLedgerData(props), {
      initialProps: params(),
    });
    await waitFor(() => expect(result.current.holdings).toHaveLength(1));
    let refresh!: Promise<void>;
    act(() => {
      refresh = result.current.refreshData();
    });
    await waitFor(() => expect(holdingsCall).toBe(2));
    act(() => result.current.resetData());
    await waitFor(() => expect(holdingsCall).toBe(3));
    await act(async () => {
      pending.resolve([holding(2, "Late Fund")]);
      await refresh;
    });
    expect(result.current.holdings).toHaveLength(0);
    expect(result.current.tabLoading).toBe(false);
  });
  it("joins an in-flight prefetch and aborts it when navigating away", async () => {
    const requests: string[] = [];
    const pendingStocks = deferred<unknown[]>();
    let aborted = false;
    apiJsonMock.mockImplementation(async (url: string, init?: RequestInit) => {
      requests.push(url);
      if (url === "/api/meta") return { current_fy: TEST_FY, pans: [], accounts: [] };
      if (url.startsWith("/api/data-health")) return { scope: "Family" };
      if (url.startsWith("/api/holdings/summary")) return {};
      if (url.startsWith("/api/holdings")) {
        if (url.includes("bucket=stocks")) {
          init?.signal?.addEventListener("abort", () => {
            aborted = true;
            const err = new Error("aborted");
            err.name = "AbortError";
            pendingStocks.reject(err);
          });
          return pendingStocks.promise;
        }
        return [holding(1, "Fund")];
      }
      if (url.startsWith("/api/lots")) return [];
      if (url.startsWith("/api/events")) return [];
      if (url.startsWith("/api/unmatched-sales")) return [];
      throw new Error(`Unhandled ${url}`);
    });
    const { result, rerender } = renderHook((props) => useLedgerData(props), {
      initialProps: params(),
    });
    await waitFor(() => expect(result.current.holdings).toHaveLength(1));
    const stocksHoldingRequests = () =>
      requests.filter(
        (url) => url.startsWith("/api/holdings?") && url.includes("bucket=stocks")
      ).length;
    await waitFor(() => expect(stocksHoldingRequests()).toBe(1), { timeout: 2000 });

    rerender(params({ selectedBucket: "stocks" }));
    await waitFor(() => expect(result.current.tabLoading).toBe(true));
    // The active load joined the prefetch instead of issuing another request.
    expect(stocksHoldingRequests()).toBe(1);

    rerender(params({ selectedBucket: "all" }));
    await waitFor(() => expect(result.current.tabLoading).toBe(false));
    expect(aborted).toBe(true);
    expect(result.current.holdings.map((h) => h.name)).toEqual(["Fund"]);
    expect(stocksHoldingRequests()).toBe(1);
  });
  it("prefetches a bucket on intent without changing the visible page", async () => {
    const requests = mockResponses();
    const { result, rerender } = renderHook((props) => useLedgerData(props), {
      initialProps: params(),
    });
    await waitFor(() => expect(result.current.holdings).toHaveLength(2));
    act(() => result.current.prefetchBucket("stocks"));
    await waitFor(
      () =>
        expect(
          requests.some(
            (url) => url.startsWith("/api/holdings?") && url.includes("bucket=stocks")
          )
        ).toBe(true)
    );
    expect(result.current.holdings).toHaveLength(2);
    expect(result.current.tabLoading).toBe(false);
    const before = requests.filter(
      (url) => url.startsWith("/api/holdings?") && url.includes("bucket=stocks")
    ).length;
    rerender(params({ selectedBucket: "stocks" }));
    await waitFor(() => expect(result.current.holdings).toHaveLength(1));
    expect(
      requests.filter(
        (url) => url.startsWith("/api/holdings?") && url.includes("bucket=stocks")
      ).length
    ).toBe(before);
  });

  it("cancels an intent prefetch when the pointer leaves", async () => {
    const requests: string[] = [];
    const pending = deferred<unknown[]>();
    let aborted = false;
    apiJsonMock.mockImplementation(async (url: string, init?: RequestInit) => {
      requests.push(url);
      if (url === "/api/meta") return { current_fy: TEST_FY, pans: [], accounts: [] };
      if (url.startsWith("/api/data-health")) return { scope: "Family" };
      if (url.startsWith("/api/holdings/summary")) return {};
      if (url.startsWith("/api/holdings")) {
        if (url.includes("bucket=stocks")) {
          init?.signal?.addEventListener("abort", () => {
            aborted = true;
            const err = new Error("aborted");
            err.name = "AbortError";
            pending.reject(err);
          });
          return pending.promise;
        }
        return [holding(1, "Fund"), holding(2, "Stock")];
      }
      if (url.startsWith("/api/lots")) return [];
      if (url.startsWith("/api/events")) return [];
      if (url.startsWith("/api/unmatched-sales")) return [];
      throw new Error(`Unhandled ${url}`);
    });
    const { result } = renderHook((props) => useLedgerData(props), {
      initialProps: params(),
    });
    await waitFor(() => expect(result.current.holdings).toHaveLength(2));
    act(() => result.current.prefetchBucket("stocks"));
    await waitFor(() =>
      expect(requests.some((url) => url.startsWith("/api/holdings?") && url.includes("bucket=stocks"))).toBe(true)
    );
    act(() => result.current.cancelBucketPrefetch("stocks"));
    await waitFor(() => expect(aborted).toBe(true));
    expect(result.current.holdings).toHaveLength(2);
  });

  it("prefetches the other PAN choices for the current tab and bucket", async () => {
    const requests: string[] = [];
    apiJsonMock.mockImplementation(async (url: string) => {
      requests.push(url);
      if (url === "/api/meta") {
        return {
          current_fy: TEST_FY,
          pans: [
            { pan: "AAAAA1111A", pan_id: "p1", label: "Me" },
            { pan: "BBBBB2222B", pan_id: "p2", label: "Spouse" },
          ],
          accounts: [],
        };
      }
      if (url.startsWith("/api/data-health")) return { scope: "Family" };
      if (url.startsWith("/api/holdings/summary")) return {};
      if (url.startsWith("/api/holdings")) {
        const pan = new URLSearchParams(url.split("?")[1] || "").get("pan_id") || "";
        return [holding(pan === "p2" ? 2 : 1, pan === "p2" ? "Spouse Fund" : "My Fund")];
      }
      if (url.startsWith("/api/lots")) return [];
      if (url.startsWith("/api/events")) return [];
      if (url.startsWith("/api/unmatched-sales")) return [];
      throw new Error(`Unhandled ${url}`);
    });
    const { result, rerender } = renderHook((props) => useLedgerData(props), {
      initialProps: params({ selectedPan: "p1" }),
    });
    await waitFor(() => expect(result.current.holdings.map((h) => h.name)).toEqual(["My Fund"]));
    act(() => result.current.prefetchPanChoices());
    await waitFor(() =>
      expect(
        requests.some(
          (url) => url.startsWith("/api/holdings?") && url.includes("pan_id=p2")
        )
      ).toBe(true)
    );
    const p2Requests = () =>
      requests.filter(
        (url) => url.startsWith("/api/holdings?") && url.includes("pan_id=p2")
      ).length;
    const before = p2Requests();
    rerender(params({ selectedPan: "p2" }));
    await waitFor(() =>
      expect(result.current.holdings.map((h) => h.name)).toEqual(["Spouse Fund"])
    );
    expect(p2Requests()).toBe(before);
  });
  it("joins the selected PAN prefetch and stops the rest of the batch", async () => {
    const requests: string[] = [];
    const pendingP2 = deferred<unknown[]>();
    apiJsonMock.mockImplementation(async (url: string) => {
      requests.push(url);
      if (url === "/api/meta") {
        return {
          current_fy: TEST_FY,
          pans: [
            { pan: "AAAAA1111A", pan_id: "p1", label: "Me" },
            { pan: "BBBBB2222B", pan_id: "p2", label: "Spouse" },
            { pan: "WWWWW1234W", pan_id: "p3", label: "Parent" },
          ],
          accounts: [],
        };
      }
      if (url.startsWith("/api/data-health")) return { scope: "Family" };
      if (url.startsWith("/api/holdings/summary")) return {};
      if (url.startsWith("/api/holdings")) {
        const pan = new URLSearchParams(url.split("?")[1] || "").get("pan_id") || "";
        if (pan === "p2") return pendingP2.promise;
        return [holding(pan === "p3" ? 3 : 1, pan === "p3" ? "Parent Fund" : "My Fund")];
      }
      if (url.startsWith("/api/lots")) return [];
      if (url.startsWith("/api/events")) return [];
      if (url.startsWith("/api/unmatched-sales")) return [];
      throw new Error(`Unhandled ${url}`);
    });
    const { result, rerender } = renderHook((props) => useLedgerData(props), {
      initialProps: params({ selectedPan: "p1" }),
    });
    await waitFor(() => expect(result.current.holdings.map((h) => h.name)).toEqual(["My Fund"]));
    act(() => result.current.prefetchPanChoices());
    await waitFor(() =>
      expect(
        requests.some(
          (url) => url.startsWith("/api/holdings?") && url.includes("pan_id=p2")
        )
      ).toBe(true)
    );
    const p2Requests = () =>
      requests.filter(
        (url) => url.startsWith("/api/holdings?") && url.includes("pan_id=p2")
      ).length;
    const before = p2Requests();
    rerender(params({ selectedPan: "p2" }));
    await waitFor(() => expect(result.current.tabLoading).toBe(true));
    expect(p2Requests()).toBe(before);
    await act(async () => {
      pendingP2.resolve([holding(2, "Spouse Fund")]);
      await Promise.resolve();
    });
    await waitFor(() =>
      expect(result.current.holdings.map((h) => h.name)).toEqual(["Spouse Fund"])
    );
    await new Promise((resolve) => setTimeout(resolve, 150));
    expect(
      requests.some(
        (url) => url.startsWith("/api/holdings?") && url.includes("pan_id=p3")
      )
    ).toBe(false);
  });
  it("skips caching an oversized payload without evicting existing scopes", async () => {
    const original = Object.getOwnPropertyDescriptor(navigator, "connection");
    Object.defineProperty(navigator, "connection", {
      configurable: true,
      value: { saveData: true },
    });
    try {
      const requests: string[] = [];
      const hugeEvents = Array.from({ length: 10000 }, (_, i) => ({
        id: i,
        event_type: "BUY",
        trade_date: ["2025", "01", "01"].join("-"),
        instrument_name: "Fund",
        quantity: "1",
        price: "1",
        amount: "1",
        fees: "0",
      }));
      apiJsonMock.mockImplementation(async (url: string) => {
        requests.push(url);
        if (url === "/api/meta") return { current_fy: TEST_FY, pans: [], accounts: [] };
        if (url.startsWith("/api/data-health")) return { scope: "Family" };
        if (url.startsWith("/api/holdings/summary")) return {};
        if (url.startsWith("/api/holdings")) return [holding(1, "Fund")];
        if (url.startsWith("/api/lots")) return [];
        if (url.startsWith("/api/events")) {
          return url.includes("bucket=big") ? hugeEvents : [];
        }
        if (url.startsWith("/api/unmatched-sales")) return [];
        throw new Error(`Unhandled ${url}`);
      });
      const count = (bucket: string) =>
        requests.filter(
          (url) => url.startsWith("/api/holdings?") && url.includes(`bucket=${bucket}`)
        ).length;
      const { result, rerender } = renderHook((props) => useLedgerData(props), {
        initialProps: params({ selectedBucket: "small" }),
      });
      await waitFor(() => expect(result.current.loadedTabs.holdings).toBe(true));
      expect(count("small")).toBe(1);
      rerender(params({ selectedBucket: "big" }));
      await waitFor(() => expect(result.current.loadedScope).toContain("bucket=big"));
      rerender(params({ selectedBucket: "small" }));
      await waitFor(() => expect(result.current.loadedScope).toContain("bucket=small"));
      expect(count("small")).toBe(1);
      rerender(params({ selectedBucket: "big" }));
      await waitFor(() => expect(count("big")).toBe(2));
    } finally {
      if (original) Object.defineProperty(navigator, "connection", original);
      else delete (navigator as Navigator & { connection?: unknown }).connection;
    }
  });
  it("drops an old cached entry when its refreshed payload becomes oversized", async () => {
    const original = Object.getOwnPropertyDescriptor(navigator, "connection");
    Object.defineProperty(navigator, "connection", {
      configurable: true,
      value: { saveData: true },
    });
    try {
      let call = 0;
      const hugeEvents = Array.from({ length: 10000 }, (_, i) => ({
        id: i,
        event_type: "BUY",
        trade_date: ["2025", "01", "01"].join("-"),
        instrument_name: "Fund",
        quantity: "1",
        price: "1",
        amount: "1",
        fees: "0",
      }));
      apiJsonMock.mockImplementation(async (url: string) => {
        if (url === "/api/meta") return { current_fy: TEST_FY, pans: [], accounts: [] };
        if (url.startsWith("/api/data-health")) return { scope: "Family" };
        if (url.startsWith("/api/holdings/summary")) return {};
        if (url.startsWith("/api/holdings")) {
          call += 1;
          return [holding(1, call === 1 ? "Old Fund" : "New Fund")];
        }
        if (url.startsWith("/api/lots")) return [];
        if (url.startsWith("/api/events")) return call === 1 ? [] : hugeEvents;
        if (url.startsWith("/api/unmatched-sales")) return [];
        throw new Error(`Unhandled ${url}`);
      });
      const { result } = renderHook((props) => useLedgerData(props), {
        initialProps: params(),
      });
      await waitFor(() =>
        expect(result.current.holdings.map((h) => h.name)).toEqual(["Old Fund"])
      );
      let refresh!: Promise<void>;
      act(() => {
        refresh = result.current.refreshData();
      });
      await waitFor(() => expect(call).toBe(2));
      await act(async () => {
        await refresh;
      });
      await waitFor(() =>
        expect(result.current.holdings.map((h) => h.name)).toEqual(["New Fund"])
      );
    } finally {
      if (original) Object.defineProperty(navigator, "connection", original);
      else delete (navigator as Navigator & { connection?: unknown }).connection;
    }
  });
  it("revalidates when the server reports a changed ledger version", async () => {
    const requests = mockResponses();
    let call = 0;
    apiJsonMock.mockImplementation(async (url: string) => {
      requests.push(url);
      if (url === "/api/meta") {
        return { current_fy: TEST_FY, pans: [], accounts: [], ledger_version: "v1" };
      }
      if (url.startsWith("/api/data-health")) return { scope: "Family" };
      if (url.startsWith("/api/holdings/summary")) return {};
      if (url.startsWith("/api/holdings")) {
        call += 1;
        return [holding(call, call === 1 ? "First Fund" : "Second Fund")];
      }
      if (url.startsWith("/api/lots")) return [];
      if (url.startsWith("/api/events")) return [];
      if (url.startsWith("/api/unmatched-sales")) return [];
      throw new Error(`Unhandled ${url}`);
    });
    const { result } = renderHook((props) => useLedgerData(props), {
      initialProps: params(),
    });
    await waitFor(() =>
      expect(result.current.holdings.map((h) => h.name)).toEqual(["First Fund"])
    );
    act(() => result.current.noteLedgerVersion("v1"));
    act(() => result.current.noteLedgerVersion("v1"));
    expect(call).toBe(1);
    act(() => result.current.noteLedgerVersion("v2"));
    await waitFor(() =>
      expect(result.current.holdings.map((h) => h.name)).toEqual(["Second Fund"])
    );
    expect(call).toBe(2);
  });
});
