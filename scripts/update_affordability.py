#!/usr/bin/env python3
"""
Automated refresh of the Housing Market & Affordability data (data/*.csv).

Recreates the method of the original Hilliard Housing Affordability Tracker
(gabe-lade.github.io/swank-program/data/hilliard-housing-tracker.html):

  sales.csv / sales_by_type.csv
      Franklin County Auditor Daily Conveyances (audr-apps.franklincountyohio.gov/conveyance),
      queried one calendar month at a time. A sale counts when it is
        non-exempt, "LAND AND BUILDING", a single parcel, land use code 510-513 or 550-556,
        and price >= $10,000.
      City = the parcel's municipal tax district (first three digits of the parcel number):
        Hilliard 050/053/054, Dublin 273/274/275, Gahanna 025/026/027, Grove City 040/042,
        Westerville 080 (Franklin County portions only). Franklin County = every district.
      Median price is rounded to the nearest $100. Price per square foot is the median of
      (price / SFLA), where SFLA (finished living area, summed across dwelling cards) comes from
      Dwelling.txt in the Auditor's monthly appraisal extract
      (apps.franklincountyauditor.com/Outside_User_Files/<year>/<date> Appraisal/Tab-Delimited.zip).
      Single-family detached = LUC 510-513, Condo / townhome = LUC 550-556 (Hilliard only).
  mortgage_rates.csv   Freddie Mac PMMS 30-year fixed, quarterly average of the weekly rates
                       (via FRED series MORTGAGE30US, falling back to Freddie Mac's own file).
  rents.csv            Zillow Observed Rent Index (all homes + multifamily, smoothed), City file
                       for the five cities and Metro file for Columbus; quarter-end month value.
  hud_ami.csv          HUD income limits, Columbus OH HUD Metro FMR Area median family income
                       (only when a HUD_API_TOKEN secret is set; otherwise add the row by hand).
  acs.csv /            ACS 5-year estimates from the Census API (only when CENSUS_API_KEY is set):
  acs_housing_mix.csv  B01003, B19013, B25003, B25070, B25024.

Rules: sales, AMI and ACS rows already in a file are left alone (hand edits stick); completed
quarters that are missing are added, and --refresh recomputes named sales quarters. Mortgage rates
and rents always mirror the current official series (PMMS and the current ZORI release), since
both publishers revise and mixing releases would create artificial jumps. Nothing is deleted.

Usage:  python scripts/update_affordability.py [--dry-run] [--refresh 2026Q1,2026Q2] [--skip-acs]
"""
import argparse, csv, datetime as dt, io, os, re, statistics, sys, time, zipfile
from collections import defaultdict

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'data')
UA = {'User-Agent': 'City of Hilliard housing dashboard updater (github.com/hilliardohio/permits)'}
TIMEOUT = 120

CITY_DISTRICTS = {
    'Hilliard': {'050', '053', '054'},
    'Dublin': {'273', '274', '275'},
    'Gahanna': {'025', '026', '027'},
    'Grove City': {'040', '042'},
    'Westerville': {'080'},
}
GEOS = ['Hilliard', 'Dublin', 'Gahanna', 'Grove City', 'Westerville', 'Franklin County']
SF_LUC = re.compile(r'^51[0-3]$')
CONDO_LUC = re.compile(r'^55[0-6]$')
QUARTER_LAG_DAYS = 30          # wait this long after a quarter ends so late recordings land
ZORI_CITIES = {'Hilliard', 'Dublin', 'Gahanna', 'Grove City', 'Westerville'}
ACS_PLACES = {'Hilliard': '35882', 'Dublin': '22694', 'Gahanna': '29106',
              'Grove City': '32592', 'Westerville': '83342'}

notes = []          # human-readable summary of what happened


def log(msg):
    print(msg, flush=True)
    notes.append(msg)


# ----------------------------------------------------------------------------- csv helpers
def read_csv(name):
    path = os.path.join(DATA, name)
    with open(path, newline='', encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    return rows


def write_csv(name, rows, fields, dry):
    path = os.path.join(DATA, name)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator='\n', extrasaction='ignore')
    w.writeheader()
    for r in rows:
        w.writerow({k: ('' if r.get(k) is None else r.get(k)) for k in fields})
    new = buf.getvalue()
    old = open(path, encoding='utf-8-sig').read() if os.path.exists(path) else ''
    if new.strip() == old.strip():
        return False
    if not dry:
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(new)
    return True


def norm_q(q):
    return re.sub(r'\s+', '', str(q)).upper()


def quarter_of(d):
    return f'{d.year}Q{(d.month - 1) // 3 + 1}'


def quarter_bounds(q):
    y, n = int(q[:4]), int(q[-1])
    start = dt.date(y, 3 * n - 2, 1)
    end = (dt.date(y + (n == 4), (3 * n) % 12 + 1, 1) - dt.timedelta(days=1))
    return start, end


def completed_quarters(since_q, today):
    out, (d, _) = [], quarter_bounds(since_q)
    while True:
        q = quarter_of(d)
        s, e = quarter_bounds(q)
        if e + dt.timedelta(days=QUARTER_LAG_DAYS) > today:
            break
        out.append(q)
        d = e + dt.timedelta(days=1)
    return out


def next_q(q):
    s, e = quarter_bounds(q)
    return quarter_of(e + dt.timedelta(days=1))


def median(vals):
    vals = [v for v in vals if v is not None]
    return statistics.median(vals) if vals else None


def get(url, **kw):
    for attempt in range(4):
        try:
            r = requests.get(url, headers=UA, timeout=TIMEOUT, **kw)
            if r.status_code == 200:
                return r
            raise RuntimeError(f'HTTP {r.status_code}')
        except Exception as e:  # noqa
            if attempt == 3:
                raise RuntimeError(f'GET {url} failed: {e}')
            time.sleep(5 * (attempt + 1))


# ----------------------------------------------------------------------------- sales
CONVEYANCE_URL = 'https://audr-apps.franklincountyohio.gov/conveyance/graphql'
CONVEYANCE_Q = ('query($i:ConveyanceVariablesTypeInput!,$s:Int,$t:Int){conveyances(input:$i,skip:$s,take:$t)'
                '{totalCount items{isExempt parcelNumber saleDate saleAmount saleType parcelCount luc}}}')


def fetch_conveyances(start, end):
    """All conveyances with sale dates in [start, end], one calendar month per request window."""
    out, d = [], start
    while d <= end:
        last = min(end, (dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1) - dt.timedelta(days=1)))
        skip, total = 0, None
        while total is None or skip < total:
            body = {'query': CONVEYANCE_Q, 'variables': {
                'i': {'minDate': f'{d.isoformat()}T00:00:00', 'maxDate': f'{last.isoformat()}T00:00:00'},
                's': skip, 't': 100}}
            for attempt in range(4):
                try:
                    r = requests.post(CONVEYANCE_URL, json=body, headers=UA, timeout=TIMEOUT)
                    j = r.json()
                    if j.get('errors'):
                        raise RuntimeError(j['errors'][0].get('message'))
                    break
                except Exception as e:  # noqa
                    if attempt == 3:
                        raise RuntimeError(f'Conveyance query {d}..{last} failed: {e}')
                    time.sleep(5 * (attempt + 1))
            seg = j['data']['conveyances']
            total = seg['totalCount']
            out.extend(seg['items'])
            if not seg['items']:
                break
            skip += 100
        d = last + dt.timedelta(days=1)
    return out


def qualifying(c):
    return (not c.get('isExempt') and c.get('saleType') == 'LAND AND BUILDING'
            and c.get('parcelCount') == 1 and (c.get('saleAmount') or 0) >= 10000
            and (SF_LUC.match(c.get('luc') or '') or CONDO_LUC.match(c.get('luc') or '')))


def geo_of(parcel):
    d = parcel[:3]
    for g, ds in CITY_DISTRICTS.items():
        if d in ds:
            return g
    return None


def dashed(parcel):
    p = re.sub(r'\D', '', parcel)
    return f'{p[:3]}-{p[3:9]}-{p[9:]}' if len(p) == 11 else parcel


def latest_appraisal_zip():
    year = dt.date.today().year
    for y in (year, year - 1):
        base = f'https://apps.franklincountyauditor.com/Outside_User_Files/{y}/'
        try:
            html = get(base).text
        except Exception:  # noqa
            continue
        dirs = sorted(set(re.findall(r'(\d{4}-\d{2}-\d{2}) Appraisal', html)))
        if dirs:
            return base + requests.utils.quote(f'{dirs[-1]} Appraisal') + '/Tab-Delimited.zip', dirs[-1]
    raise RuntimeError('Could not find an Auditor appraisal extract folder')


def load_sfla(parcels):
    url, label = latest_appraisal_zip()
    log(f'Square footage: Auditor appraisal extract {label}')
    r = get(url)
    z = zipfile.ZipFile(io.BytesIO(r.content))
    name = next(n for n in z.namelist() if n.lower().startswith('dwelling'))
    sfla = defaultdict(float)
    with z.open(name) as f:
        reader = csv.reader(io.TextIOWrapper(f, encoding='utf-8-sig', errors='replace'), delimiter='\t', quotechar='"')
        hdr = [h.strip().strip('"').lstrip('\ufeff').upper() for h in next(reader)]
        i_id, i_sf = hdr.index('PARCEL ID'), hdr.index('SFLA')
        for row in reader:
            if len(row) > i_sf and row[i_id] in parcels:
                try:
                    sfla[row[i_id]] += float(row[i_sf] or 0)
                except ValueError:
                    pass
    return sfla


def summarize_sales(sales, sfla):
    """sales: list of qualifying conveyances for one quarter. Returns (geo rows, type rows)."""
    def stats(rows):
        prices = [r['saleAmount'] for r in rows]
        ppsf = [r['saleAmount'] / sfla[dashed(r['parcelNumber'])]
                for r in rows if sfla.get(dashed(r['parcelNumber']), 0) > 0]
        mp = median(prices)
        return (len(rows), None if mp is None else int(round(mp / 100.0) * 100),
                None if not ppsf else int(round(median(ppsf))))
    geo_rows, type_rows = {}, {}
    for g in GEOS:
        rows = sales if g == 'Franklin County' else [s for s in sales if geo_of(s['parcelNumber']) == g]
        geo_rows[g] = stats(rows)
    hil = [s for s in sales if geo_of(s['parcelNumber']) == 'Hilliard']
    for label, rx in (('Single-family detached', SF_LUC), ('Condo / townhome', CONDO_LUC)):
        n, p, _ = stats([s for s in hil if rx.match(s['luc'])])
        type_rows[label] = (n, p)
    return geo_rows, type_rows


def update_sales(today, refresh, dry):
    sales_rows = read_csv('sales.csv')
    type_rows = read_csv('sales_by_type.csv')
    have = {norm_q(r['quarter']) for r in sales_rows}
    last = max(have)
    todo = [q for q in completed_quarters(next_q(last), today)]
    todo = sorted(set(todo) | {q for q in refresh if q >= '2025Q4'})
    if not todo:
        log(f'Sales: up to date through {last}.')
        return False
    log(f'Sales: computing {", ".join(todo)} from Auditor daily conveyances')
    per_q = {}
    for q in todo:
        s, e = quarter_bounds(q)
        conv = fetch_conveyances(s, e)
        per_q[q] = [c for c in conv if qualifying(c)]
        log(f'  {q}: {len(conv)} conveyances, {len(per_q[q])} qualifying residential sales')
    parcels = {dashed(c['parcelNumber']) for rows in per_q.values() for c in rows}
    sfla = load_sfla(parcels)
    for q in todo:
        g_stats, t_stats = summarize_sales(per_q[q], sfla)
        sales_rows = [r for r in sales_rows if norm_q(r['quarter']) != q]
        type_rows = [r for r in type_rows if norm_q(r['quarter']) != q]
        for g in GEOS:
            n, p, pp = g_stats[g]
            sales_rows.append({'quarter': q, 'geography': g, 'sales': n, 'median_price': p, 'median_ppsf': pp})
        for t, (n, p) in t_stats.items():
            type_rows.append({'quarter': q, 'type': t, 'sales': n, 'median_price': p})
        h = g_stats['Hilliard']
        log(f'  {q} Hilliard: {h[0]} sales, median ${h[1]:,}, ${h[2]}/sq ft' if h[1] else f'  {q} Hilliard: no sales')
    order = {g: i for i, g in enumerate(GEOS)}
    sales_rows.sort(key=lambda r: (order.get(r['geography'], 99), norm_q(r['quarter'])))
    type_rows.sort(key=lambda r: (r['type'] != 'Single-family detached', norm_q(r['quarter'])))
    a = write_csv('sales.csv', sales_rows, ['quarter', 'geography', 'sales', 'median_price', 'median_ppsf'], dry)
    b = write_csv('sales_by_type.csv', type_rows, ['quarter', 'type', 'sales', 'median_price'], dry)
    return a or b


# ----------------------------------------------------------------------------- mortgage rates
def weekly_pmms():
    try:
        r = get('https://fred.stlouisfed.org/graph/fredgraph.csv?id=MORTGAGE30US')
        out = []
        for row in csv.DictReader(io.StringIO(r.text)):
            d = row.get('observation_date') or row.get('DATE')
            v = row.get('MORTGAGE30US')
            if d and v not in (None, '', '.'):
                out.append((dt.date.fromisoformat(d), float(v)))
        if out:
            return out, 'FRED MORTGAGE30US (Freddie Mac PMMS)'
    except Exception as e:  # noqa
        log(f'  FRED unavailable ({e}); trying Freddie Mac directly')
    import openpyxl
    r = get('https://www.freddiemac.com/pmms/docs/historicalweeklydata.xlsx')
    wb = openpyxl.load_workbook(io.BytesIO(r.content), read_only=True, data_only=True)
    out = []
    for row in wb.worksheets[0].iter_rows(values_only=True):
        if row and isinstance(row[0], (dt.datetime, dt.date)) and isinstance(row[1], (int, float)):
            d = row[0].date() if isinstance(row[0], dt.datetime) else row[0]
            out.append((d, float(row[1])))
    return out, 'Freddie Mac PMMS historical weekly file'


def update_rates(today, sales_quarters, dry):
    rows = read_csv('mortgage_rates.csv')
    weekly, src = weekly_pmms()
    by_q = defaultdict(list)
    for d, v in weekly:
        by_q[quarter_of(d)].append(v)
    current = {norm_q(r['quarter']): r['rate'] for r in rows}
    changed = []
    for q in sorted(set(current) | set(sales_quarters)):
        if q not in by_q:
            continue
        s, e = quarter_bounds(q)
        if e > today:  # quarter not finished
            continue
        val = f'{sum(by_q[q]) / len(by_q[q]):.2f}'
        if current.get(q) != val:
            changed.append(f'{q} {current.get(q, "—")}→{val}')
            current[q] = val
    if changed:
        log(f'Mortgage rates ({src}): ' + ', '.join(changed))
    else:
        log('Mortgage rates: no change.')
    return write_csv('mortgage_rates.csv', [{'quarter': q, 'rate': current[q]} for q in sorted(current)],
                     ['quarter', 'rate'], dry)


# ----------------------------------------------------------------------------- rents (ZORI)
def update_rents(sales_quarters, dry):
    rows = read_csv('rents.csv')
    cur = {(norm_q(r['quarter']), r['geography']): r['rent'] for r in rows}
    base = 'https://files.zillowstatic.com/research/public_csvs/zori/'
    series = {}
    city = csv.DictReader(io.StringIO(get(base + 'City_zori_uc_sfrcondomfr_sm_month.csv').text))
    for r in city:
        if r.get('State') == 'OH' and r.get('RegionName') in ZORI_CITIES and 'Columbus' in (r.get('Metro') or ''):
            series[r['RegionName']] = r
    metro = csv.DictReader(io.StringIO(get(base + 'Metro_zori_uc_sfrcondomfr_sm_month.csv').text))
    for r in metro:
        if r.get('RegionName', '').startswith('Columbus, OH'):
            series['Columbus metro'] = r
    missing = (ZORI_CITIES | {'Columbus metro'}) - set(series)
    if missing:
        log(f'  ZORI has no series for: {", ".join(sorted(missing))}')
    added, checks = [], []
    quarters = sorted({q for q, _ in cur} | set(sales_quarters))
    for g, r in series.items():
        months = {k[:7]: v for k, v in r.items() if re.match(r'\d{4}-\d{2}-\d{2}$', k)}
        for q in quarters:
            y, n = int(q[:4]), int(q[-1])
            v = months.get(f'{y}-{3 * n:02d}')
            if v in (None, ''):
                continue
            val = str(int(round(float(v))))
            old = cur.get((q, g))
            if old in (None, ''):
                added.append(f'{q} {g}')
            elif old != val:
                checks.append(f'{q} {g} {old}→{val}')
            cur[(q, g)] = val
    if added:
        log(f'Rents (Zillow ZORI): added {len(added)} values through {max(a.split()[0] for a in added)}')
    else:
        log('Rents: no new quarters.')
    if checks:
        log(f'  Zillow revised {len(checks)} earlier values (file now matches the current ZORI release), e.g. ' + '; '.join(checks[-4:]))
    order = ['Hilliard', 'Dublin', 'Gahanna', 'Grove City', 'Westerville', 'Columbus metro']
    out = [{'quarter': q, 'geography': g, 'rent': v} for (q, g), v in cur.items() if v not in (None, '')]
    out.sort(key=lambda r: (order.index(r['geography']) if r['geography'] in order else 99, r['quarter']))
    return write_csv('rents.csv', out, ['quarter', 'geography', 'rent'], dry)


# ----------------------------------------------------------------------------- HUD AMI
def update_ami(today, dry):
    rows = read_csv('hud_ami.csv')
    have = {int(r['year']) for r in rows}
    token = os.environ.get('HUD_API_TOKEN')
    if today.year in have:
        log(f'HUD AMI: {today.year} already present.')
        return False
    if not token:
        log(f'HUD AMI: no {today.year} row yet. Add it by hand (huduser.gov income limits, Columbus OH HUD Metro FMR Area) '
            'or set a HUD_API_TOKEN repository secret to automate this.')
        return False
    # Columbus, OH HUD Metro FMR Area entity id
    url = f'https://www.huduser.gov/hudapi/public/il/data/METRO18140M18140?year={today.year}'
    r = requests.get(url, headers={**UA, 'Authorization': f'Bearer {token}'}, timeout=TIMEOUT)
    if r.status_code != 200:
        log(f'HUD AMI: {today.year} not published yet (HTTP {r.status_code}).')
        return False
    data = r.json().get('data', {})
    mfi = data.get('median_income')
    if not mfi:
        log('HUD AMI: response had no median_income; add the row by hand.')
        return False
    rows.append({'year': today.year, 'ami': int(mfi)})
    log(f'HUD AMI: added {today.year} = ${int(mfi):,}')
    return write_csv('hud_ami.csv', sorted(rows, key=lambda r: int(r['year'])), ['year', 'ami'], dry)


# ----------------------------------------------------------------------------- ACS
ACS_VARS = (['B01003_001E', 'B19013_001E', 'B25003_001E', 'B25003_003E', 'B25070_001E', 'B25070_007E',
             'B25070_008E', 'B25070_009E', 'B25070_010E', 'B25070_011E'] +
            [f'B25024_{i:03d}E' for i in range(1, 12)])


def acs_year(year, key):
    get_ = 'NAME,' + ','.join(ACS_VARS)
    base = f'https://api.census.gov/data/{year}/acs/acs5'
    out = {}
    for g, place in ACS_PLACES.items():
        r = requests.get(base, params={'get': get_, 'for': f'place:{place}', 'in': 'state:39', 'key': key},
                         headers=UA, timeout=TIMEOUT)
        if r.status_code != 200:
            return None
        hdr, vals = r.json()
        out[g] = dict(zip(hdr, vals))
    r = requests.get(base, params={'get': get_, 'for': 'county:049', 'in': 'state:39', 'key': key},
                     headers=UA, timeout=TIMEOUT)
    if r.status_code != 200:
        return None
    hdr, vals = r.json()
    out['Franklin County'] = dict(zip(hdr, vals))
    return out


def update_acs(today, dry):
    key = os.environ.get('CENSUS_API_KEY')
    rows = read_csv('acs.csv')
    latest = max(int(r['year']) for r in rows)
    if not key:
        log(f'ACS: through {latest}. Set a CENSUS_API_KEY repository secret to add new years automatically.')
        return False
    changed = False
    for year in range(latest + 1, today.year):
        d = acs_year(year, key)
        if d is None:
            log(f'ACS: {year} 5-year estimates not published yet.')
            break
        f = lambda r, v: float(r[v] or 0)  # noqa
        for g, r in d.items():
            if not r['NAME'].split(',')[0].lower().startswith(g.split()[0].lower()):
                raise RuntimeError(f'ACS geography mismatch for {g}: {r["NAME"]}')
            burden_den = f(r, 'B25070_001E') - f(r, 'B25070_011E')
            rows.append({'year': year, 'geography': g, 'pop': int(f(r, 'B01003_001E')),
                         'med_hh_income': int(f(r, 'B19013_001E')),
                         'renter_share': round(f(r, 'B25003_003E') / f(r, 'B25003_001E'), 3),
                         'renter_burden': round(sum(f(r, f'B25070_{i:03d}E') for i in (7, 8, 9, 10)) / burden_den, 3)})
        mix = []
        for g, r in d.items():
            tot = f(r, 'B25024_001E')
            mix.append({'geography': g,
                        'sf_detached': round(f(r, 'B25024_002E') / tot, 3),
                        'sf_attached': round(f(r, 'B25024_003E') / tot, 3),
                        'units_2_4': round((f(r, 'B25024_004E') + f(r, 'B25024_005E')) / tot, 3),
                        'units_5plus': round(sum(f(r, f'B25024_{i:03d}E') for i in (6, 7, 8, 9)) / tot, 3),
                        'other': round((f(r, 'B25024_010E') + f(r, 'B25024_011E')) / tot, 3)})
        write_csv('acs_housing_mix.csv', mix, ['geography', 'sf_detached', 'sf_attached', 'units_2_4', 'units_5plus', 'other'], dry)
        log(f'ACS: added {year} 5-year estimates')
        changed = True
    if not changed:
        log(f'ACS: up to date through {latest}.')
        return False
    rows.sort(key=lambda r: (r['geography'], int(r['year'])))
    return write_csv('acs.csv', rows, ['year', 'geography', 'pop', 'med_hh_income', 'renter_share', 'renter_burden'], dry)


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--refresh', default='', help='comma-separated quarters to recompute, e.g. 2026Q1,2026Q2')
    ap.add_argument('--skip-acs', action='store_true')
    ap.add_argument('--today', default='', help='override today (YYYY-MM-DD) for testing')
    a = ap.parse_args()
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    refresh = [norm_q(q) for q in a.refresh.split(',') if q.strip()]
    changed, failures = [], []
    steps = [('sales', lambda: update_sales(today, refresh, a.dry_run))]
    for name, fn in steps:
        try:
            if fn():
                changed.append(name)
        except Exception as e:  # noqa
            failures.append(f'{name}: {e}')
            log(f'!! {name} failed: {e}')
    sales_qs = sorted({norm_q(r['quarter']) for r in read_csv('sales.csv')})
    for name, fn in [('mortgage rates', lambda: update_rates(today, sales_qs, a.dry_run)),
                     ('rents', lambda: update_rents(sales_qs, a.dry_run)),
                     ('HUD AMI', lambda: update_ami(today, a.dry_run)),
                     ('ACS', (lambda: False) if a.skip_acs else (lambda: update_acs(today, a.dry_run)))]:
        try:
            if fn():
                changed.append(name)
        except Exception as e:  # noqa
            failures.append(f'{name}: {e}')
            log(f'!! {name} failed: {e}')
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a') as f:
            f.write('## Housing market data update\n\n' + '\n'.join(f'- {n}' for n in notes) + '\n')
    with open(os.path.join(ROOT, '.update-notes.txt'), 'w') as f:
        f.write('\n'.join(notes))
    log(f'Changed: {", ".join(changed) or "nothing"}')
    if failures:
        sys.exit(1)


if __name__ == '__main__':
    main()
