# AMFI fund tax class decisions

Chavanni derives a mutual fund's tax class from its kind, name, ticker, AMFI category, and sub-category (`core/tax/fund_class.py`). Two AI research agents independently classified all 104 AMFI category headings and 419 sample schemes from [Tax rules](tax-rules.md) and SEBI's February 2026 categorisation circular, and a third agent checked disagreements against official texts. **No chartered accountant or tax professional reviewed these classifications.**

- Agreement before arbitration: 96 of 104 headings and 386 of 419 schemes.
- Expected classes and certainty levels for every heading/scheme are in `tests/fixtures/amfi_fund_classes.json`; the classifier is tested against all of them.
- Decision rule: use official evidence (Acts, Finance Acts, CBDT/SEBI circulars). Where evidence does not settle a case, choose the reading that does not understate tax and mark it `guess` (shown as "not verified").

## Primary sources

- CBDT consolidated Income-tax Act, 1961: s.50AA, s.111A, s.112A
- Memorandum to Finance (No. 2) Bill, 2024 (pp. 35–36)
- SEBI circular `HO/24/13/15(2)2026-IMD-RAC4/I/5764/2026`, 26 Feb 2026, incl. Annexures B and C
- Income-tax Act, 2025: s.76, s.196, s.198 (from tax year 2026-27)

## Key decisions

| Case | Decision | Evidence level |
| --- | --- | --- |
| Domestic FoF holding one Indian equity ETF | FY 2023-25: `specified_mf`; FY 2025-26 onward: `equity_oriented` (old s.50AA and s.112A overlap literally; new s.50AA excludes it) | FY 2023-25 `guess`; from FY 2025-26 settled `amfi` |
| Multi-underlying domestic `Passive FOF` without "ETF" | `specified_mf` in both periods unless the name says domestic equity (then `specified_mf` / `other` from FY 2025-26); never assume `equity_oriented` | `guess` |
| Conservative Hybrid FoF (75–90% debt schemes) | `specified_mf` in both periods | `guess` (Annexure C entry not quoted in evidence file) |
| Thematic/sectoral equity funds | `equity_oriented`, except explicit foreign-market markers (International, Global, US, Japan, Taiwan, Asia, China, Europe, World, Overseas, Nasdaq) | Settled for named domestic funds; category rule by name |
| Retirement and Children's funds (Solution-Oriented) | `specified_mf` in both periods; do not infer equity/other from plan names; pure-debt plans are settled `specified_mf` | `guess` except unambiguous debt plans |
| Overseas FoFs and ETFs from FY 2025-26 | Always `specified_mf` before; from FY 2025-26 debt/fixed-income signals → `specified_mf`, equity/REIT/index/thematic-equity signals → `other`, opaque country-only names → `specified_mf` | Settled by signals; opaque names `guess` |
| US Treasury debt overseas FoFs | `specified_mf` in both periods | Settled under new s.50AA text (no CBDT clarification that a foreign Treasury ETF is a "Mutual Fund") |
| Legacy `Growth` and `Income` headings | `specified_mf` in both periods (legacy Growth schemes have no statutory asset floor); debt/income schemes settle `specified_mf` | Growth and hybrid Income `guess`; pure debt settled |
| Arbitrage, Equity Savings, Aggressive Hybrid | `equity_oriented` (SEBI floors: 65% equity & equity-related) | Verified for SEBI bands and s.112A; Supported for gross spot equity in cash-futures arbitrage |
| Balanced Advantage / Dynamic Asset Allocation, Multi-Asset, Life Cycle | `specified_mf` in both periods (no fixed equity floor; debt can exceed 65%) | `guess` |
| Gold and Silver ETFs/funds | `specified_mf` in FY 2023-24 and FY 2024-25; `other` from FY 2025-26 | Verified |
| Income Plus Arbitrage FoFs | `specified_mf` in both periods (SEBI "up to 65%" debt schemes can hit the new `>=65%` test) | `guess` |

## Review fixes

- `120035 HSBC Brazil Fund` corrected to `guess | specified_mf / specified_mf`: bare country name gives no debt/equity signal.
- `153394 ICICI Prudential Nifty EV & New Age Automotive ETF FOF` corrected to `guess | specified_mf / equity_oriented` like other single-ETF domestic equity FoFs.
- 26 live passive/multi-factor/Conservative Hybrid FoFs moved from `specified_mf / other` to `specified_mf / specified_mf`; 13 single-ETF domestic equity FoF families keep classes but change source from `guess` to `amfi` from 1 Apr 2025.
- The classifier keeps a source per period (`before_source` / `from_fy2025_source`), so a sale from 1 Apr 2025 is not labelled or excluded as a guess.

## Spot checks and caveats

Fifty agreed entries were spot-checked, including `142589 DSP NIFTY 1D Rate Liquid ETF` (`specified_mf`), `150531 Kotak Nifty MNC ETF` (`equity_oriented`, domestic companies with foreign promoters), `154943 Motilal Oswal Nifty REITS & Realty ETF` (`guess | specified_mf / other`), `148666 Nippon India Multi - Asset Omni FoF` (`guess | specified_mf / specified_mf`), and `146727 ICICI Prudential Retirement Fund Pure Debt Plan` (`settled | specified_mf / specified_mf`). Full per-entry notes remain in `tests/fixtures/amfi_fund_classes.json` and the arbitration record in git history.
