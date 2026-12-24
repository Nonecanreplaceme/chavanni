import { formatDayMonth } from "../lib/istDate";
import type { ChartTokens } from "./theme";

/**
 * A date axis on which distance means time. Points are `[as_of, value]` with the plain
 * "YYYY-MM-DD" date, which ECharts reads as a local day, so no time zone can move it.
 */
export function dateAxis(tokens: ChartTokens, fontSize = 11) {
  return {
    type: "time" as const,
    minInterval: 24 * 3600 * 1000,
    axisLine: { lineStyle: { color: tokens.rule } },
    axisLabel: {
      color: tokens.inkMuted,
      fontSize,
      hideOverlap: true,
      formatter: { year: "{yyyy}", month: "{MMM}", day: "{d} {MMM}" },
    },
    // The tooltip's heading: always the full day, not the unit of the axis labels.
    axisPointer: {
      label: {
        formatter: ({ value }: { value: unknown }) => {
          const d = new Date(Number(value));
          const pad = (n: number) => String(n).padStart(2, "0");
          return formatDayMonth(`${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`);
        },
      },
    },
  };
}
