# Housing Market & Affordability data

Everything in the dashboard's **Housing Market & Affordability** and **Context (ACS)** sections is calculated from the CSV files in this folder. To update the dashboard, add rows to these files. The KPIs, year-over-year changes, "Income Needed" figures, the Latest Quarter table and the "as of" labels all update on their own. You don't need to edit `index.html`.

## How to edit a file on GitHub

1. Open the file in this folder on github.com and click the pencil icon (**Edit this file**).
2. Add the new rows at the bottom, using the same column order as the header line. Keep one row per line, with no spaces after the commas.
3. Click **Commit changes…** and commit to `main`. The live page updates within a minute or two.

You can also open a file in Excel, add the rows, and **Save As → CSV**. Then upload it on GitHub with **Add file → Upload files**, which replaces the old copy.

Quarters are written as `2026Q2`. Plain numbers are best (`386000`), but `$386,000` is also accepted.

## Quarterly update (after each quarter ends)

| File | What to add | Source |
|---|---|---|
| `sales.csv` | One row **for each geography** (Hilliard, Dublin, Gahanna, Grove City, Westerville, Franklin County): `quarter,geography,sales,median_price,median_ppsf` | Franklin County Auditor conveyance (sales) data. Use valid residential sales recorded in the quarter, then take the count, median sale price and median price per square foot for each city. |
| `sales_by_type.csv` | Two Hilliard rows: `quarter,type,sales,median_price`, with type `Single-family detached` (land use codes 510–513) and `Condo / townhome` (land use codes 550–556) | The same Auditor extract, Hilliard only, split by land use code |
| `mortgage_rates.csv` | One row: `quarter,rate`, the average 30-year fixed rate for the quarter in percent (e.g. `6.25`) | Freddie Mac PMMS, freddiemac.com/pmms (historical data file). Average the weekly rates in the quarter. |
| `rents.csv` | One row for each geography (Hilliard, Dublin, Gahanna, Grove City, Westerville, Columbus metro): `quarter,geography,rent` | Zillow Observed Rent Index (ZORI): zillow.com/research/data → Rentals → ZORI, All Homes + Multifamily, Smoothed. Use the "City" file, or the "Metro" file for Columbus. Take the value for the last month of the quarter. |

The page treats the **latest quarter in `sales.csv`** as the current quarter. If that quarter has no mortgage rate, or a geography is missing, the page shows a "Data check" note under the KPIs. Rents can lag sales by a quarter, because the rent KPI uses the newest Hilliard rent row on its own.

## Annual updates

| File | When | What to add | Source |
|---|---|---|---|
| `hud_ami.csv` | Each spring, when HUD publishes new income limits | `year,ami`: the Columbus, OH HUD Metro FMR Area median family income | huduser.gov → Income Limits. Until a new year's row is added, the page carries the most recent year forward. |
| `acs.csv` | Each December, when new ACS 5-year estimates come out | One row for each geography: `year,geography,pop,med_hh_income,renter_share,renter_burden` (shares as decimals, e.g. `0.313`). `year` is the last year of the 5-year window. | data.census.gov, ACS 5-Year: B01003 (population), B19013 (median household income), B25003 (renter-occupied ÷ total occupied), B25070 (renters paying 30%+ of income ÷ renters with computed ratio) |
| `acs_housing_mix.csv` | Same time as `acs.csv` | **Replace** each geography's row with the latest shares: `sf_detached, sf_attached, units_2_4, units_5plus, other` | ACS table B25024 (Units in Structure) |

## Assumptions

`affordability_settings.csv` holds the assumptions behind "Income Needed": down payment, property tax rate, insurance, PMI and the 30% housing-cost standard. If you change a value there, the whole Income Needed series, the KPI and the table are recalculated. The methodology note on the page also updates to show the new values.

## History

Data through 2026 Q1 was carried over unchanged from the earlier Hilliard Housing Affordability Tracker (gabe-lade.github.io/swank-program/data/hilliard-housing-tracker.html). That tracker flagged mortgage rates from 2025 Q3 on as close estimates, so replace those rows with the Freddie Mac quarterly averages when convenient. It also noted that 2025 Q3 sales are missing about 6% of recording days.
