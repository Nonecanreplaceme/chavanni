import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { OverviewHero } from "./OverviewHero";

type OverviewResponse = components["schemas"]["OverviewResponse"];

const hero = (privacy: boolean) =>
  render(
    <OverviewHero
      data={
        {
          net_worth: "512000",
          total_invested: "10000",
          total_gain: "2000",
          fd_snapshot_value: "500000",
          twr_pct: "12.0",
          benchmark_twr_pct: "10.0",
          benchmark_label: "Nifty 50 (no dividends)",
          holdings_count: 2,
          cost_unknown_count: 0,
          unpriced_count: 0,
          xirr_excluded_count: 1,
        } as unknown as OverviewResponse
      }
      privacy={privacy}
      syncing={false}
      onNavigate={vi.fn()}
      onSyncAll={vi.fn()}
    />
  );

describe("OverviewHero", () => {
  it("says how much Invested leaves out and which Nifty figure is compared", () => {
    const { container, unmount } = hero(false);
    expect(screen.getByText("Leaves out ₹5.00 L of FD balances")).toBeTruthy();
    expect(container.textContent).toContain("Nifty 50 (no dividends): +10.0%");
    unmount();
    // Privacy mode hides that amount too.
    expect(hero(true).container.textContent).not.toContain("5.00");
  });
});
