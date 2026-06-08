# TM Printers — IML Label Quoting System

In-house, deterministic costing for In-Mould Label (IML) quotes.
A faithful, structured replacement for the Excel quote sheet, with
versioned rates, saved quote history, an interactive cost curve, and
one-click branded PDF estimates.

## Why this exists

The Excel sheet's pricing logic is sound but lives as hand-typed
numbers that drift over time. This system locks the validated formulas
into a tested engine and turns the one moving number — the headline
rate — into a versioned, dated setting.

The core model (validated against 848 historical bucket prices, 100%
reproduced — 90.8% exact, the rest hand-typed geometry drift within 10%):

    consumed_sqm = reel_width(mm) * repeat(mm) / ups / 1_000_000
    foil_add     = (foil_A * foil_B / ups) / 1e6 * foil_rate   (foil_rate = 20)
    bucket_price = consumed_sqm * bucket_rate + foil_add        (Rs/unit)
    HEADLINE QUOTE = the Bucket C (50K–100K) price

Each of the four volume buckets uses a DIFFERENT rate from the library,
and the headline quote shown to the customer is the Bucket C price.

Bucket rates:
    March 2026:   A 48 / B 42 / C 35 / D 32
    Apr–Jun 2026: A 52 / B 45 / C 38 / D 35  (current)

## Architecture

    app.py            Streamlit UI (4 tabs) — thin layer, no maths
      |
      |-- cost_engine.py   Pure, validated formulas + step/smooth curve
      |-- rates.py         Versioned rate library + SQLite quote store
      |-- pdf_builder.py   Branded INR estimate PDF (ReportLab)
      |
    test_engine.py    Replays all 212 historical quotes (proof gate)

Nothing is computed in the UI. All maths is in cost_engine (pure,
testable); all rates and persistence are in rates (SQLite).

## Tabs

- **Quote Builder** — enter customer/product/specs + dimensions; geometry
  auto-suggests (repeat = cyl x pi, reel = roundup(max(A,B)+20); ups is a
  starting estimate to confirm). Live 4-bucket pricing grid, order total,
  save, and download estimate PDF.
- **Cost Curve** — unit price vs quantity. Step line = committed quote
  (with honest boundary cliffs); smooth dashed line = marginal-cost
  reference (Calyx-style overlay).
- **Rate Manager** — view every rate version; create a new version when
  RM/OH costs move (additive — old versions never change, so past quotes
  stay reproducible).
- **History** — search/browse saved quotes, win/loss tracking, recall any
  quote at its stamped rate version, re-download its PDF.

## Setup

    pip install -r requirements.txt
    streamlit run app.py

Place the four source CSVs (NEW_IML_Quotes_*.csv) in this folder if you
want to run the validation harness:

    python3 test_engine.py        # expect 0 genuine mismatches, exit 0

The SQLite database (tm_iml_quotes.db) is created automatically on first
run and seeded with the validated rate history (v1=March A48/B42/C35/D32, v2=current A52/B45/C38/D35).

## Deploying

Deploys to Streamlit Community Cloud like any Streamlit app: push this
folder to a Git repo and point Streamlit Cloud at app.py. Note that
Streamlit Cloud storage is ephemeral — for persistent quote history in
production, point TM_IML_DB at a mounted volume or migrate the SQLite
schema in rates.py to Postgres/Supabase.

## Roadmap (not yet built)

- Bottom-up cost engine (film kg, ink coverage, cylinder amortization,
  spoilage, labor, OH -> margin -> price) feeding the rate library, for
  precise reaction to RM movements.
- Import-data / RM-rate feeds to update rates automatically.
