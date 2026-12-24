import React, { useState } from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import { Money } from "../money/Money";
import { Button, Checkbox, Field, Input } from "../ui";

type Deposit = components["schemas"]["FixedDepositDto"];
type Change = components["schemas"]["FixedDepositChangeResponse"];

export function FixedDepositDetails({
  deposit, instrumentId, privacy, canAdd, onAdd, onChanged,
}: {
  deposit: Deposit;
  instrumentId: number;
  privacy: boolean;
  canAdd: boolean;
  onAdd: () => void;
  onChanged: (instrumentId: number) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [reference, setReference] = useState("");
  const [clearReference, setClearReference] = useState(false);
  const [rate, setRate] = useState("");
  const [maturity, setMaturity] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const summary = deposit.tracking === "summary";

  function startEditing() {
    setEditing(true);
    setReference("");
    setClearReference(false);
    setRate(deposit.rate_pct ?? "");
    setMaturity(deposit.maturity_date ?? "");
    setError("");
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const details = {
      account_id: deposit.account_id,
      rate_pct: rate.trim() || null,
      maturity_date: maturity || null,
      ...(reference.trim() ? { reference } : clearReference ? { reference: null } : {}),
    };
    try {
      const response = await apiJson<Change>(
        `/api/fixed-deposits/${instrumentId}`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(details),
        },
      );
      await onChanged(response.instrument_id);
      setEditing(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the fixed deposit.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label={`Fixed deposit details · ${deposit.account_label}`}
      className="space-y-3 rounded-box border border-rule p-3">
      <header>
        <h3 className="font-semibold">Fixed deposit details</h3>
        <p className="text-ink-muted">
          {deposit.account_label}
          {deposit.reference_masked && !privacy && ` · FD ${deposit.reference_masked}`}
        </p>
      </header>
      {summary && (
        <p className="text-ink-muted">Bank snapshot as of {deposit.as_of}</p>
      )}
      <dl className="grid grid-cols-2 gap-x-2 gap-y-2">
        {(summary ? [
          ["Bank-reported balance", deposit.balance],
          ["Reported principal", deposit.reported_principal],
          ["Projected maturity value", deposit.projected_maturity_value],
        ] : [
          ["Principal recorded", deposit.principal],
          ["Interest credited", deposit.interest_credited],
          ["Withdrawals recorded", deposit.withdrawals],
          ["Current balance", deposit.balance],
        ]).map(([label, value]) => (
          <div key={label}>
            <dt className="text-ink-muted">{label}</dt>
            <dd><Money value={value} privacy={privacy} decimals={2} /></dd>
          </div>
        ))}
        <div><dt className="text-ink-muted">Annual interest rate</dt>
          <dd>{deposit.rate_pct ? `${deposit.rate_pct}%` : "—"}</dd></div>
        {deposit.opening_date && <div><dt className="text-ink-muted">Opening date</dt>
          <dd>{deposit.opening_date}</dd></div>}
        <div><dt className="text-ink-muted">Maturity date</dt>
          <dd>{deposit.maturity_date ?? "—"}</dd></div>
      </dl>

      {!editing && !summary && (
        <div className="flex flex-wrap gap-2">
          {canAdd && <Button size="sm" onClick={onAdd}>Record FD transaction</Button>}
          <Button size="sm" onClick={startEditing}>Edit FD details</Button>
        </div>
      )}
      {editing && (
        <form onSubmit={submit} className="space-y-2 border-t border-rule pt-2">
          <h4 className="font-semibold">Edit FD details</h4>
          <Field label={deposit.reference_masked ? "New FD account or receipt reference" : "FD account or receipt reference (optional)"}>
            <Input
              value={reference}
              maxLength={128}
              autoComplete="off"
              spellCheck={false}
              disabled={clearReference}
              onChange={(event) => setReference(event.target.value)} />
          </Field>
          {deposit.reference_masked && (
            <Checkbox
              label="Clear the saved reference"
              checked={clearReference}
              onCheckedChange={(checked) => {
                setReference("");
                setClearReference(checked);
              }}
            />
          )}
          <div className="grid grid-cols-2 gap-2">
            <Field label="Annual rate % (optional)">
              <Input
                value={rate}
                maxLength={16}
                inputMode="decimal"
                onChange={(event) => setRate(event.target.value)} />
            </Field>
            <Field label="Maturity (optional)">
              <Input
                type="date"
                value={maturity}
                onChange={(event) => setMaturity(event.target.value)} />
            </Field>
          </div>
          {error && <p role="alert" className="text-error">{error}</p>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" size="sm" variant="primary" disabled={busy}>
              Save FD details
            </Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => setEditing(false)}>Cancel</Button>
          </div>
        </form>
      )}
    </section>
  );
}
