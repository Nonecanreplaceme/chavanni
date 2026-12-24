/** The same day `months` later, or the last day of a shorter month (31 Jan, then 28 Feb). */
export function nextMonthly(isoDate: string, months: number): string {
  const [year, month, day] = isoDate.split("-").map(Number);
  const index = year * 12 + (month - 1) + months;
  const y = Math.floor(index / 12);
  const m = (index % 12) + 1;
  const lastDay = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return [y, String(m).padStart(2, "0"), String(Math.min(day, lastDay)).padStart(2, "0")].join("-");
}

/** The most further dates one entry can have; the server checks the same. */
export const MAX_REPEATS = 119;

/** The year and month of a date. */
export function monthOf(isoDate: string): string {
  return isoDate.slice(0, 7);
}

/** Every monthly date after the first, up to and including `until`. */
export function monthlyDates(first: string, until: string): string[] {
  const dates: string[] = [];
  if (!first || !until) return dates;
  // One more than fits, so a longer run is refused instead of cut short.
  for (let n = 1; n <= MAX_REPEATS + 1; n++) {
    const next = nextMonthly(first, n);
    if (next > until) break;
    dates.push(next);
  }
  return dates;
}
