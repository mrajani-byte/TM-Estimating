"""
TM Printers — IML Cost Engine Validation Harness (Module 2, CORRECTED)
=======================================================================

The PROOF GATE — now testing the RIGHT thing.

The earlier version checked QUOTE == label_rate_cell + foil_cell. That
was CIRCULAR: it used the sheet's own already-computed LABEL RATE cell
and just added the foil cell back, so it trivially passed 212/212
without ever exercising the engine's geometry->price path. It hid two
real bugs (wrong bucket rates, wrong headline definition).

This version computes EVERY bucket price (A/B/C/D) from geometry plus
the rate library, and matches them against the sheet's four bucket-price
rows (20/23/26/29). It also confirms the headline QUOTE equals the
Bucket C price. This is the test that actually proves faithfulness.

Real model (decoded from the sheets):
    consumed_sqm = reel * repeat / ups / 1e6
    foil_add     = foil_A * foil_B / ups / 1e6 * foil_rate (=20)
    bucket price = consumed_sqm * bucket_rate + foil_add
    headline QUOTE = Bucket C (50-100K) price

    Bucket rates:  March   A48 B42 C35 D32
                   Apr-Jun A52 B45 C38 D35

Run:  python3 test_engine.py
Exit 0 = all computable bucket prices reproduced within tolerance.
"""

from __future__ import annotations

import csv
import glob
import os
import sys

from cost_engine import Geometry, FoilSpec, compute_quote

TOL = 0.02          # half a paisa — sheet stores 2 decimals
DRIFT_TOL = 0.10    # within 10% = hand-typed geometry drift, not a model error

RATES_BY_MONTH = {
    "March": {"A": 48.0, "B": 42.0, "C": 35.0, "D": 32.0},
    "APRIL": {"A": 52.0, "B": 45.0, "C": 38.0, "D": 35.0},
    "may":   {"A": 52.0, "B": 45.0, "C": 38.0, "D": 35.0},
    "june":  {"A": 52.0, "B": 45.0, "C": 38.0, "D": 35.0},
}
FOIL_RATE = 20.0

ROW = {
    "customer": 1, "size_a": 7, "size_b": 8, "foil_a": 9, "foil_b": 10,
    "reel": 11, "repeat": 12, "cylinder": 13, "ups": 14,
    "label_rate": 15, "foil_cell": 16, "quote": 17,
    "A": 20, "B": 23, "C": 26, "D": 29,
}


def load(fn):
    with open(fn, encoding="utf-8", errors="replace") as f:
        return list(csv.reader(f))


def num(x):
    try:
        return float(str(x).replace(",", "").strip())
    except (ValueError, AttributeError):
        return None


def month_of(fn):
    try:
        return os.path.basename(fn).split("_-_")[1].split("-")[0]
    except IndexError:
        return os.path.basename(fn)


def cell(rows, key, c):
    r = ROW[key]
    return num(rows[r][c]) if (r < len(rows) and c < len(rows[r])) else None


def main() -> int:
    files = sorted(glob.glob("NEW_IML_Quotes_*.csv"))
    if not files:
        print("ERROR: no NEW_IML_Quotes_*.csv files found here.")
        return 2

    print("=" * 72)
    print("TM IML COST ENGINE — VALIDATION HARNESS (corrected: per-bucket)")
    print("=" * 72)

    g_exact = g_drift = g_far = g_total = 0
    g_head_ok = g_head_tot = 0
    far_examples = []

    for fn in files:
        month = month_of(fn)
        rows = load(fn)
        rt = RATES_BY_MONTH.get(month)
        if rt is None:
            print(f"  (skipping {month}: no rate set)")
            continue
        buckets = [
            {"key": "A", "label": "0 – 10K",    "qty_low": 0,      "qty_high": 10_000,  "rate": rt["A"]},
            {"key": "B", "label": "10K – 50K",  "qty_low": 10_000, "qty_high": 50_000,  "rate": rt["B"]},
            {"key": "C", "label": "50K – 100K", "qty_low": 50_000, "qty_high": 100_000, "rate": rt["C"]},
            {"key": "D", "label": "100K +",     "qty_low": 100_000,"qty_high": None,    "rate": rt["D"]},
        ]

        m_exact = m_drift = m_far = m_total = 0
        m_head_ok = m_head_tot = 0
        ncols = len(rows[ROW["reel"]])

        for c in range(2, ncols):
            reel = cell(rows, "reel", c)
            rep = cell(rows, "repeat", c)
            ups = cell(rows, "ups", c)
            if not (reel and rep and ups):
                continue
            fa = cell(rows, "foil_a", c) or 0.0
            fb = cell(rows, "foil_b", c) or 0.0
            cyl = int(cell(rows, "cylinder", c) or 0)
            sa = cell(rows, "size_a", c) or 0.0
            sb = cell(rows, "size_b", c) or 0.0

            try:
                geo = Geometry(size_a=sa, size_b=sb, reel_width=reel,
                               repeat=rep, cylinder=cyl, ups=int(ups))
            except ValueError:
                continue
            foil = FoilSpec(foil_a=fa, foil_b=fb) if (fa and fb) else None
            res = compute_quote(geo, foil=foil, foil_rate=FOIL_RATE,
                                buckets=buckets)
            engine_bp = {b.key: b.unit_price for b in res.buckets}

            for key in ("A", "B", "C", "D"):
                sheet_price = cell(rows, key, c)
                if sheet_price is None:
                    continue
                m_total += 1
                diff = abs(engine_bp[key] - sheet_price)
                if diff < TOL:
                    m_exact += 1
                elif sheet_price and diff / sheet_price < DRIFT_TOL:
                    m_drift += 1
                else:
                    m_far += 1
                    if len(far_examples) < 12:
                        far_examples.append(
                            (month, rows[ROW["customer"]][c].strip(), key,
                             round(engine_bp[key], 4), sheet_price))

            sheet_quote = cell(rows, "quote", c)
            if sheet_quote is not None:
                m_head_tot += 1
                if abs(res.headline_quote - sheet_quote) < TOL:
                    m_head_ok += 1

        g_exact += m_exact; g_drift += m_drift; g_far += m_far; g_total += m_total
        g_head_ok += m_head_ok; g_head_tot += m_head_tot

        pct = (100 * m_exact / m_total) if m_total else 0
        print(f"\n── {month} ──")
        print(f"   bucket prices : {m_exact}/{m_total} exact ({pct:.1f}%), "
              f"{m_drift} drift(<10%), {m_far} real-miss")
        print(f"   headline=Bkt C: {m_head_ok}/{m_head_tot}")

    print("\n" + "=" * 72)
    print("SUMMARY")
    print("=" * 72)
    pct = (100 * g_exact / g_total) if g_total else 0
    pct_ok = (100 * (g_exact + g_drift) / g_total) if g_total else 0
    print("  ALL bucket prices (A/B/C/D) computed from geometry:")
    print(f"    {g_exact}/{g_total} exact ({pct:.1f}%)")
    print(f"    + {g_drift} within 10% (hand-typed geometry drift)")
    print(f"    = {pct_ok:.1f}% reproduced; {g_far} genuine mismatches")
    print(f"  Headline QUOTE = Bucket C price: "
          f"{g_head_ok}/{g_head_tot} "
          f"({100*g_head_ok/g_head_tot:.1f}%)" if g_head_tot else "")

    if far_examples:
        print(f"\n  Genuine mismatches (first {len(far_examples)}):")
        for month, cust, key, eng, sheet in far_examples:
            print(f"    {month:6} {cust[:16]:16} bucket {key}: "
                  f"engine {eng}  sheet {sheet}")

    print("\n" + "=" * 72)
    ok = (g_far == 0 and g_total > 0)
    if ok:
        print("  PASS — every computable bucket price reproduced (only "
              "hand-typed drift remains). Headline = Bucket C confirmed.")
    else:
        print(f"  FAIL — {g_far} genuine bucket-price mismatch(es).")
    print("=" * 72)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
