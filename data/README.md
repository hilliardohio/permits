# Housing Market & Affordability data

Everything in the dashboard's **Housing Market & Affordability** and **Context (ACS)** sections is calculated from the CSV files in this folder. These files are updated automatically each month (see below), and you can also edit them by hand. The KPIs, year-over-year changes, "Income Needed" figures, the Latest Quarter table and the "as of" labels all update on their own. You don't need to edit `index.html`.

## Automatic updates

A scheduled job (`.github/workflows/update-affordability.yml`, running `scripts/update_affordability.py`) refreshes these files on the **20th of every month** and commits any changes. You can also run it any time: on GitHub, go to **Actions → Update housing market data → Run workflow**. That form also has a dry-run option and a box for recomputing specific quarters. The job follows the original tracker's documented method:

| File | Source | What the job does |
|---|---|---|
| `sales.csv`, `sales_by_type.csv` | Franklin County Auditor **Daily Conveyances** (audr-apps.franklincountyohio.gov/conveyance) plus the **Dwelling** table in the Auditor's monthly appraisal extract (apps.franklincountyauditor.com/Outside_User_Files) | Adds each quarter once it has been over for 30 days. A sale counts if it is non-exempt, land and building, a single parcel, land use 510–513 (single-family) or 550–556 (condo/townhome), and $10,000 or more. City is set by the parcel's municipal tax district: Hilliard 050/053/054, Dublin 273–275, Gahanna 025–027, Grove City 040/042, Westerville 080. Price per sq ft is the median of price ÷ finished living area (SFLA). |
| `mortgage_rates.csv` | Freddie Mac PMMS 30-year fixed (via FRED, series MORTGAGE30US) | Keeps every quarter equal to the official quarterly average of the weekly rates. That replaced the old tracker's estimated rates for 2025 Q3–2026 Q1. |
| `rents.csv` | Zillow ZORI (City and Metro files) | Keeps every quarter equal to the current ZORI release's quarter-end month value. Zillow revises its smoothed index, so earlier values can shift slightly. |
| `hud_ami.csv` | HUD income limits API | Adds the new year once HUD publishes it. **Requires a `HUD_API_TOKEN` secret.** Without it, the job reminds you to add the row by hand. |
| `acs.csv`, `acs_housing_mix.csv` | Census ACS 5-year API | Adds each new year of 5-year estimates. **Requires a `CENSUS_API_KEY` secret.** |

Sales, AMI and ACS rows already in the files are left alone, so hand edits stick. Mortgage rates and rents always follow the publisher's current numbers. To recompute a quarter on purpose, enter it in the "Quarters to recompute" box when you run the workflow.

**Setting up the two keys (one time):** get a free Census key at api.census.gov/data/key_signup.html and a free HUD token at huduser.gov/hudapi/public/register. Then on GitHub go to **Settings → Secrets and variables → Actions → New repository secret** and add them as `CENSUS_API_KEY` and `HUD_API_TOKEN`.

If a source is unavailable, the job still saves whatever it could update, then marks the run as failed. GitHub emails you about failed runs, and the run's summary page shows which source didn't respond.

## How to edit a file on GitHub

1. Open the file in this folder on github.com and click the pencil icon (**Edit this file**).
2. Add the new rows at the bottom, using the same column order as the header line. Keep one row per line, with no spaces after the commas.
3. Click **Commit changes…** and commit to `main`. The live page updates within a minute or two.

You can also open a file in Excel, add the rows, and **Save As → CSV**. Then upload it on GitHub with **Add file → Upload files**, which replaces the old copy.

Quarters are written as `2026Q2`. Plain numbers are best (`386000`), but `$386,000` is also accepted.

## Updating by hand (quarterly, if needed)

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

Data through 2026 Q1 was carried over unchanged from the earlier Hilliard Housing Affordability Tracker (gabe-lade.github.io/swank-program/data/hilliard-housing-tracker.html). The automated update has since replaced its estimated mortgage rates with Freddie Mac's actual averages, and its rents with the current ZORI release. Sales history before 2026 Q2 is the tracker's. Re-running 2026 Q1 with the automated method reproduced the tracker's Hilliard figures exactly (94 sales, $386,000, $223/sq ft). The tracker noted that 2025 Q3 sales are missing about 6% of recording days.
