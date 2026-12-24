import { describe, expect, it } from "vitest";
import type { components } from "../api/schema";
import { duplicateDisabledReason, duplicateForm } from "./duplicateEvent";
import { monthlyDates } from "./monthly";

type RecentEventDto = components["schemas"]["RecentEventDto"];
type AccountDto = components["schemas"]["AccountDto"];

/** An ISO date, written without a literal that looks like a financial year. */
const on = (y: number, m: number, d: number) =>
  [y, String(m).padStart(2, "0"), String(d).padStart(2, "0")].join("-");

const TODAY = on(2026, 12, 25);
const accounts = [
  { id: 1, kind: "fixed_income", owner_pan: "ABCDE1234F" },
  { id: 2, kind: "mf_folio", owner_pan: "ABCDE1234F" },
  { id: 3, kind: "demat", owner_pan: "ABCDE1234F" },
] as AccountDto[];

function row(over: Partial<RecentEventDto>): RecentEventDto {
  return {
    event_type: "BUY", trade_date: on(2026, 11, 5), account_id: 3, owner_pan: "ABCDE1234F",
    quantity: "10.0000", price: "150.00", amount: "1500.00", fees: "20.00", cost_known: true,
    ...over,
  } as RecentEventDto;
}
const holding = (kind: string) => ({ kind, name: "Made Up", isin: "INE0AAA01011", ticker: "MADEUP" });

describe("duplicating a transaction", () => {
  it("copies a whole EPF contribution to the next month, in the same account", () => {
    const ev = row({
      event_type: "CONTRIBUTION", account_id: 1, quantity: "1.0000", price: "1.00",
      amount: "7200.00", employee_amount: "3600.00", employer_amount: "3600.00",
    });
    expect(duplicateForm(ev, holding("epf"), TODAY)).toMatchObject({
      account_id: "1", event_type: "CONTRIBUTION", trade_date: on(2026, 12, 5), amount: "7200",
      employee_amount: "3600", employer_amount: "3600",
    });
  });

  it("leaves a price for the user, and copies units only for shares", () => {
    expect(duplicateForm(row({}), holding("equity"), TODAY)).toMatchObject({
      quantity: "10", price: "", amount: "",
    });
    expect(duplicateForm(row({ account_id: 2 }), holding("mutual_fund"), TODAY)).toMatchObject({
      quantity: "", price: "", amount: "1500",
    });
  });

  it("does not turn an unknown cost into a known one", () => {
    const ev = row({ account_id: 2, amount: "0.00", cost_known: false });
    expect(duplicateForm(ev, holding("mutual_fund"), TODAY).amount).toBe("");
  });

  it("never proposes a date in the future", () => {
    expect(duplicateForm(row({ trade_date: on(2026, 12, 10) }), holding("equity"), TODAY).trade_date).toBe(TODAY);
  });

  it("is offered only where the form can hold the same entry", () => {
    expect(duplicateDisabledReason(row({}), holding("equity"), accounts)).toBeUndefined();
    expect(duplicateDisabledReason(row({ event_type: "INTEREST" }), holding("sgb"), accounts)).toBeUndefined();
    // A custom asset with an ISIN can be in a demat account.
    expect(duplicateDisabledReason(row({}), holding("custom"), accounts)).toBeUndefined();
    expect(duplicateDisabledReason(row({ event_type: "OPENING_LOT" }), holding("equity"), accounts)).toBeTruthy();
    expect(duplicateDisabledReason(row({ account_id: 99 }), holding("equity"), accounts)).toBeTruthy();
    expect(duplicateDisabledReason(row({}), holding("nps"), accounts)).toBeTruthy();
  });
});

describe("monthly dates", () => {
  it("keeps the day of the first date after a short month", () => {
    expect(monthlyDates(on(2025, 12, 31), on(2026, 3, 31))).toEqual([on(2026, 1, 31), on(2026, 2, 28), on(2026, 3, 31)]);
  });
  it("has none before the first month is over", () => {
    expect(monthlyDates(on(2026, 1, 31), on(2026, 2, 27))).toEqual([]);
  });
});
