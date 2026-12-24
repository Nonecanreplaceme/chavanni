import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { CorporateActions } from "./CorporateActions";

type CorporateActionDto = components["schemas"]["CorporateActionDto"];

afterEach(() => vi.unstubAllGlobals());

it("doesn't say that nothing is saved while the figures are worked out after a save", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) =>
      new Response(JSON.stringify(url.includes("preview") ? { accounts: [], warnings: [] } : { id: 5 }))
    )
  );
  const panel = (actions: CorporateActionDto[]) => (
    <CorporateActions
      instrumentId={1}
      actions={actions}
      canAdd
      wholeUnits
      allotmentLeadDays={90}
      privacy={false}
      onChanged={async () => undefined}
    />
  );
  const user = userEvent.setup();
  const before: CorporateActionDto[] = [];
  const { rerender } = render(panel(before));
  expect(screen.getByText(/No corporate action is saved/)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Add corporate action" }));
  await user.type(screen.getByLabelText(/^New shares/), "1");
  await user.type(screen.getByLabelText(/held/i), "1");
  const save = screen.getByRole("button", { name: /^Save/ });
  await waitFor(() => expect((save as HTMLButtonElement).disabled).toBe(false));
  await user.click(save);

  expect(await screen.findByText(/Saved. Updating this holding/)).toBeTruthy();
  expect(screen.queryByText(/No corporate action is saved/)).toBeNull();
  rerender(panel([]));
  expect(screen.queryByText(/Updating this holding/)).toBeNull();
});
