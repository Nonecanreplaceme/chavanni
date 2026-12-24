/** Units as the API sends them ("12000", "7.5") with Indian digit grouping. */
export function formatUnits(units: string | number, decimals?: number): string {
  const n = Number(units);
  if (!Number.isFinite(n) || units === "") return String(units);
  return n
    .toLocaleString("en-IN", {
      minimumFractionDigits: decimals ?? 0,
      maximumFractionDigits: decimals ?? 4,
    })
    .replace("-", "−");
}

/** A stored number with Indian commas and every digit it has, for a change someone approves. */
export function groupDigits(value: string): string {
  const m = /^(-?)(\d+)(\.\d+)?$/.exec(value);
  if (!m) return value;
  const whole = m[2].replace(/(\d)(?=(\d\d)+\d$)/g, "$1,");
  return `${m[1] ? "−" : ""}${whole}${m[3] ?? ""}`;
}
