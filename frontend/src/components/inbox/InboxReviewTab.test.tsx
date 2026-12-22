import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../lib/api";
import { InboxReviewTab } from "./InboxReviewTab";

const mockApiJson = vi.fn();

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return {
    ...actual,
    apiJson: (...args: unknown[]) => mockApiJson(...args),
  };
});

const PANS = [
  { pan: "ABCDE1234F", pan_id: "pan_1", label: "Primary", is_primary: true },
];

describe("InboxReviewTab", () => {
  beforeEach(() => {
    mockApiJson.mockReset();
  });

  it("renders change-set preview, handles 409 preview_stale with Refresh preview preserving option choice", async () => {
    const listResp = {
      items: [
        {
          id: 42,
          kind: "change_set",
          state: "pending",
          producer: "mcp_token:1",
          producer_label: "Claude Agent",
          title: "Split INE002A01018 (2:1)",
          summary: "1 operation (2 options from 2 sources)",
          source_count: 2,
          transcribed_by_agent: false,
          out_of_scope_pan: false,
          option_count: 2,
          applied_result: null,
          error: null,
          created_at: new Date(2026, 0, 10).toISOString(),
          updated_at: new Date(2026, 0, 10, 0, 5).toISOString(),
          resolved_at: null,
        },
      ],
      pending_count: 1,
      review_queue_version: "v1",
    };
    const detailResp = {
      ...listResp.items[0],
      sources: [],
      owner_choices: { selected_option_id: "option-1" },
      preview_revision: "rev-1",
      evidence: [
        { source: "NSE Circular", url: "https://example.com/nse", quote: "2:1 stock split" },
      ],
      options: [
        { id: "option-1", label: "Split 2:1", operations: [], evidence: [], producer_label: "Claude Agent" },
        { id: "option-2", label: "Split 5:1", operations: [], evidence: [], producer_label: "Other Agent" },
      ],
    };
    const makePreview = (rev: string, optId: string) => ({
      item_id: 42,
      kind: "change_set",
      state: "pending",
      preview_revision: rev,
      owner_choices: { selected_option_id: optId },
      selected_option_id: optId,
      statement_preview: null,
      change_set_preview: {
        as_of: new Date(2026, 0, 10).toISOString().slice(0, 10),
        can_apply: true,
        blocking_errors: [],
        warnings: [],
        operations: [
          { index: 0, action_kind: "SPLIT", description: `Split (${optId})`, status: "ready", message: "Ready" },
        ],
        account_impacts: [
          {
            account_id: 1,
            account_label: "Zerodha · ZRD-1",
            owner_pan_masked: "******234F",
            instrument_id: 10,
            instrument_name: "Reliance Industries",
            isin: "INE002A01018",
            before_units: "10",
            after_units: optId === "option-2" ? "50" : "20",
            delta_units: optId === "option-2" ? "40" : "10",
            before_cost: "10000.00",
            after_cost: "10000.00",
          },
        ],
      },
    });

    mockApiJson.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/api/review-items?state=all")) return listResp;
      if (url === "/api/review-items/42") return detailResp;
      if (url === "/api/review-items/42/preview") {
        const body = JSON.parse(String(init?.body || "{}"));
        const opt = body.owner_choices?.selected_option_id || "option-1";
        return makePreview(opt === "option-2" ? "rev-2" : "rev-1", opt);
      }
      if (url === "/api/review-items/42/approve") {
        const body = JSON.parse(String(init?.body || "{}"));
        if (body.preview_revision === "rev-2") {
          throw new ApiError(
            409,
            "Preview is out of date.",
            "Preview is out of date.",
            { code: "preview_stale" }
          );
        }
        return { ...detailResp, state: "applied" };
      }
      throw new Error(`Unexpected URL: ${url}`);
    });

    render(<InboxReviewTab pans={PANS} privacy={false} />);

    await screen.findByText("NSE Circular");
    expect(screen.getByText("Reliance Industries")).toBeTruthy();

    // Pick option-2
    fireEvent.click(screen.getByLabelText(/Split 5:1/));
    await screen.findByText("50");

    // Approve hits 409 preview_stale -> shows Refresh preview banner preserving option-2
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await screen.findByText(/Preview is out of date/);
    const refreshButtons = screen.getAllByRole("button", { name: "Refresh preview" });
    fireEvent.click(refreshButtons[refreshButtons.length - 1]);
    await waitFor(() => {
      expect(screen.queryByText(/Preview is out of date/)).toBeNull();
    });
    expect((screen.getByLabelText(/Split 5:1/) as HTMLInputElement).checked).toBe(true);
  });

  it("shows Transcribed by an agent badge and out-of-scope PAN warning on statement items", async () => {
    const item = {
      id: 7,
      kind: "statement",
      state: "pending",
      producer: "mcp_token:2",
      producer_label: "Submitter",
      title: "Agent Statement",
      summary: "1 event",
      source_count: 1,
      transcribed_by_agent: true,
      out_of_scope_pan: true,
      option_count: 0,
      applied_result: null,
      error: null,
      created_at: new Date(2026, 0, 10).toISOString(),
      updated_at: new Date(2026, 0, 10).toISOString(),
      resolved_at: null,
      sources: [],
      owner_choices: {},
      preview_revision: "rev-s1",
      evidence: [],
      options: [],
      filename: "stmt.statement-v1.json",
    };
    mockApiJson.mockImplementation(async (url: string) => {
      if (url.startsWith("/api/review-items?state=all")) {
        return { items: [item], pending_count: 1, review_queue_version: "v1" };
      }
      if (url === "/api/review-items/7") return item;
      if (url === "/api/review-items/7/preview") {
        return {
          item_id: 7,
          kind: "statement",
          state: "pending",
          preview_revision: "rev-s1",
          owner_choices: {},
          selected_option_id: null,
          change_set_preview: null,
          statement_preview: {
            file_sha256: "abc",
            filename: "stmt.statement-v1.json",
            source_kind: "statement_v1",
            parser_version: "statement-v1",
            already_imported: false,
            existing_import_id: null,
            transcribed_by_agent: true,
            out_of_scope_pan: true,
            new_count: 1,
            duplicate_count: 0,
            conflict_count: 0,
            skipped_before_count: 0,
            snapshot_count: 0,
            unconfirmed_accounts: [],
            diff_events: [],
            warnings: [],
          },
        };
      }
      throw new Error(`Unexpected URL: ${url}`);
    });

    render(<InboxReviewTab pans={PANS} privacy={false} />);
    await screen.findByText("Transcribed by an agent");
    expect(screen.getByText(/Out-of-scope PAN/i)).toBeTruthy();
  });
});
