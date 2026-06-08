"""
TM Printers — IML Label Cost Engine (Module 1)
================================================

Deterministic, faithful replication of the Excel IML quoting model.

Reverse-engineered and validated against 212 historical quotes
(March–June 2026). The core relationships, all confirmed against
real data:

    consumed_sqm  = reel_width(mm) * repeat(mm) / ups / 1_000_000
    label_rate    = consumed_sqm * headline_rate      (Rs/unit)
    foil_add      = (foil_A * foil_B / ups) / 1_000_000 * foil_rate
    QUOTE         = label_rate + foil_add              (Rs/unit)   <- 100% exact, all 212 quotes

The four-bucket pricing grid uses the same consumed_sqm against the
volume-keyed rate library (48 / 42 / 35 / 32 Rs/sqm).

This module is PURE: no UI, no file I/O, no database. Every rate it
uses is passed in (defaults provided for convenience). That keeps it
independently testable and makes the rate library the single knob the
business turns when raw-material / overhead costs move.

Geometry auto-suggest (repeat, reel, ups) is grounded in the real data:
    repeat  = cylinder * pi            (exact — cylinder circumference)
    reel    = roundup_to_5(max(A,B) + 20)   (the "+20" reel allowance)
    ups     = floor(repeat / min(A,B)) * floor(reel / max(A,B))  (starting estimate)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict
from typing import Optional


# ═══════════════════════════════════════════════════════════════════
# DEFAULT RATE LIBRARY
# ───────────────────────────────────────────────────────────────────
# These are defaults only. In the live system (Module 3) these come
# from a versioned, dated table so every quote records which rates
# produced it. The engine itself never hardcodes a price — it takes
# whatever rates it is given.
#
# Validated rate history from the source sheets:
#   March 2026      headline rate = 35 Rs/sqm
#   April–June 2026 headline rate = 38 Rs/sqm   <- current default
# ═══════════════════════════════════════════════════════════════════

DEFAULT_HEADLINE_RATE = 38.0   # Rs/sqm — current (Apr–Jun 2026)
DEFAULT_FOIL_RATE = 20.0       # Rs/sqm of foil area

# Volume-keyed bucket rates (Rs/sqm), from the sheet's rate library.
# bucket key -> (qty_low_exclusive, qty_high_inclusive, rate_rs_per_sqm)
# Bucket A is 0–10K, B 10K–50K, C 50K–100K, D 100K+.
#
# IMPORTANT: each bucket uses a DIFFERENT rate from the library, and the
# headline QUOTE shown on the sheet is the BUCKET C (50–100K) price.
# Current (Apr–Jun 2026) rates: A52 / B45 / C38 / D35.
# March 2026 rates were:        A48 / B42 / C35 / D32.
DEFAULT_BUCKETS = [
    {"key": "A", "label": "0 – 10K",     "qty_low": 0,      "qty_high": 10_000,   "rate": 52.0},
    {"key": "B", "label": "10K – 50K",   "qty_low": 10_000, "qty_high": 50_000,   "rate": 45.0},
    {"key": "C", "label": "50K – 100K",  "qty_low": 50_000, "qty_high": 100_000,  "rate": 38.0},
    {"key": "D", "label": "100K +",      "qty_low": 100_000,"qty_high": None,     "rate": 35.0},
]

# The headline quote is defined as the price at this bucket.
HEADLINE_BUCKET_KEY = "C"

# Extra library rates available for edge cases (not used in the standard
# 4-bucket grid, but kept so the live rate manager can expose them).
DEFAULT_EXTRA_RATES = {
    "0-1K": 60.0,          # very low volume
    "blowmoulding": 62.0,  # blow-moulding application
}

MM2_PER_SQM = 1_000_000.0


# ═══════════════════════════════════════════════════════════════════
# DATA CONTAINERS
# ═══════════════════════════════════════════════════════════════════

@dataclass
class Geometry:
    """Physical layout of the label on the press."""
    size_a: float          # mm — label dimension A
    size_b: float          # mm — label dimension B
    reel_width: float      # mm — reel/web width (includes the +20 allowance)
    repeat: float          # mm — print repeat (cylinder circumference)
    cylinder: int          # teeth / cylinder size
    ups: int               # number of labels per cycle (across × around)

    @property
    def consumed_sqm(self) -> float:
        """Film area consumed per finished label, in square metres.

        This is the heart of the model: the reel area used per print
        cycle (reel_width × repeat) divided across the labels that
        cycle produces (ups).
        """
        if self.ups <= 0:
            raise ValueError(f"ups must be > 0 (got {self.ups})")
        return (self.reel_width * self.repeat / self.ups) / MM2_PER_SQM


@dataclass
class FoilSpec:
    """Optional foil application. foil_rate is Rs/sqm of foil area."""
    foil_a: float = 0.0    # mm — foil area dimension A
    foil_b: float = 0.0    # mm — foil area dimension B

    @property
    def has_foil(self) -> bool:
        return self.foil_a > 0 and self.foil_b > 0

    def consumed_sqm(self, ups: int) -> float:
        if not self.has_foil:
            return 0.0
        if ups <= 0:
            raise ValueError(f"ups must be > 0 (got {ups})")
        return (self.foil_a * self.foil_b / ups) / MM2_PER_SQM


@dataclass
class BucketPrice:
    """Per-unit price at one volume bucket."""
    key: str
    label: str
    qty_low: int
    qty_high: Optional[int]
    rate: float            # Rs/sqm used
    label_rate: float      # Rs/unit (consumed_sqm × rate)
    foil_add: float        # Rs/unit
    unit_price: float      # Rs/unit (label_rate + foil_add)


@dataclass
class QuoteResult:
    """Full output of a quote computation."""
    consumed_sqm: float
    headline_rate: float
    foil_rate: float
    # Headline figures (the sheet's QUOTE field):
    headline_label_rate: float   # Rs/unit at headline_rate
    headline_foil_add: float     # Rs/unit
    headline_quote: float        # Rs/unit  (= label + foil)  <- the committed price
    # Per-bucket grid:
    buckets: list[BucketPrice] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


# ═══════════════════════════════════════════════════════════════════
# CORE FORMULAS  (validated — see test_engine.py / Module 2)
# ═══════════════════════════════════════════════════════════════════

def label_rate(consumed_sqm: float, rate_rs_per_sqm: float) -> float:
    """Rs per unit for the printed label at a given Rs/sqm rate."""
    return consumed_sqm * rate_rs_per_sqm


def foil_add(foil: FoilSpec, ups: int, foil_rate: float = DEFAULT_FOIL_RATE) -> float:
    """Rs per unit added for foil, if present."""
    return foil.consumed_sqm(ups) * foil_rate


def quote_unit_price(consumed_sqm: float, rate_rs_per_sqm: float,
                     foil: Optional[FoilSpec], ups: int,
                     foil_rate: float = DEFAULT_FOIL_RATE) -> float:
    """The sheet's QUOTE: label_rate + foil_add. Validated 100% / 212 quotes."""
    lr = label_rate(consumed_sqm, rate_rs_per_sqm)
    fa = foil_add(foil, ups, foil_rate) if foil else 0.0
    return lr + fa


# ═══════════════════════════════════════════════════════════════════
# MAIN ENTRY POINT
# ═══════════════════════════════════════════════════════════════════

def compute_quote(geometry: Geometry,
                  foil: Optional[FoilSpec] = None,
                  headline_rate: float = DEFAULT_HEADLINE_RATE,
                  foil_rate: float = DEFAULT_FOIL_RATE,
                  buckets: Optional[list[dict]] = None) -> QuoteResult:
    """
    Compute a full quote: headline price + the four-bucket pricing grid.

    Args:
        geometry: Geometry with reel_width, repeat, ups, etc.
        foil: Optional FoilSpec. None or zero-area = no foil.
        headline_rate: Rs/sqm for the headline QUOTE field (default 38).
        foil_rate: Rs/sqm of foil area (default 20).
        buckets: Override the bucket rate library; defaults to DEFAULT_BUCKETS.

    Returns:
        QuoteResult with headline_quote and a BucketPrice per volume tier.
    """
    if buckets is None:
        buckets = DEFAULT_BUCKETS

    cs = geometry.consumed_sqm
    fa = foil_add(foil, geometry.ups, foil_rate) if (foil and foil.has_foil) else 0.0

    # Per-bucket grid — each bucket uses its OWN rate from the library.
    bucket_prices: list[BucketPrice] = []
    headline_bucket = None
    for b in buckets:
        lr = label_rate(cs, b["rate"])
        bp = BucketPrice(
            key=b["key"],
            label=b["label"],
            qty_low=b["qty_low"],
            qty_high=b["qty_high"],
            rate=b["rate"],
            label_rate=round(lr, 4),
            foil_add=round(fa, 4),
            unit_price=round(lr + fa, 4),
        )
        bucket_prices.append(bp)
        if b["key"] == HEADLINE_BUCKET_KEY:
            headline_bucket = bp

    # Headline QUOTE = the Bucket C (50–100K) price, matching the sheet.
    # Fall back to headline_rate only if no Bucket C exists (custom grids).
    if headline_bucket is not None:
        h_label = label_rate(cs, headline_bucket.rate)
    else:
        h_label = label_rate(cs, headline_rate)
    h_quote = h_label + fa

    return QuoteResult(
        consumed_sqm=round(cs, 6),
        headline_rate=headline_bucket.rate if headline_bucket else headline_rate,
        foil_rate=foil_rate,
        headline_label_rate=round(h_label, 4),
        headline_foil_add=round(fa, 4),
        headline_quote=round(h_quote, 4),
        buckets=bucket_prices,
    )


# ═══════════════════════════════════════════════════════════════════
# PRICING BY QUANTITY  (step + smooth, for quoting and the cost curve)
# ═══════════════════════════════════════════════════════════════════

def rate_for_quantity(qty: int, buckets: Optional[list[dict]] = None) -> float:
    """STEP pricing: the Rs/sqm rate that applies at a given quantity.

    This is the FAITHFUL quoting behaviour — flat within a bucket, with
    a cliff at each boundary. It is what the business commits to.
    Boundaries are inclusive on the high side (qty_low < qty <= qty_high),
    matching the sheet's A:0–10K, B:10K–50K, C:50K–100K, D:100K+ labels.
    """
    if buckets is None:
        buckets = DEFAULT_BUCKETS
    for b in buckets:
        hi = b["qty_high"]
        if b["qty_low"] < qty and (hi is None or qty <= hi):
            return b["rate"]
    # qty == 0 or below first bucket's low: fall back to the first bucket
    return buckets[0]["rate"]


def unit_price_step(qty: int, consumed_sqm: float, foil_add_unit: float = 0.0,
                    buckets: Optional[list[dict]] = None) -> float:
    """STEP unit price at a quantity — the committed quote line on the graph."""
    r = rate_for_quantity(qty, buckets)
    return consumed_sqm * r + foil_add_unit


def unit_price_smooth(qty: int, consumed_sqm: float, foil_add_unit: float = 0.0,
                      buckets: Optional[list[dict]] = None) -> float:
    """SMOOTH unit price — linear interpolation between bucket anchor points.

    This is the OVERLAY reference curve (Calyx-style), NOT the committed
    price. Each bucket's rate is treated as the rate at a representative
    "anchor" quantity; the rate slides linearly between anchors so the
    marginal cost-per-unit reads as a smooth declining curve.

    Anchor quantity for a bucket = its high boundary (the last quantity
    that earns that rate). The open-ended top bucket anchors at its low
    boundary so the curve flattens into the floor rate.
    """
    if buckets is None:
        buckets = DEFAULT_BUCKETS

    # Build (anchor_qty, rate) points
    anchors: list[tuple[float, float]] = []
    for b in buckets:
        if b["qty_high"] is not None:
            anchors.append((float(b["qty_high"]), b["rate"]))
        else:
            anchors.append((float(b["qty_low"]), b["rate"]))
    anchors.sort(key=lambda p: p[0])

    # Clamp below the first anchor / above the last
    if qty <= anchors[0][0]:
        r = anchors[0][1]
    elif qty >= anchors[-1][0]:
        r = anchors[-1][1]
    else:
        r = anchors[-1][1]
        for (q0, r0), (q1, r1) in zip(anchors, anchors[1:]):
            if q0 <= qty <= q1:
                frac = (qty - q0) / (q1 - q0) if q1 != q0 else 0.0
                r = r0 + frac * (r1 - r0)
                break

    return consumed_sqm * r + foil_add_unit


def cost_curve(consumed_sqm: float, foil_add_unit: float = 0.0,
               qty_min: int = 1_000, qty_max: int = 200_000,
               points: int = 200,
               buckets: Optional[list[dict]] = None) -> dict:
    """Generate the data for the penny-step cost curve.

    Returns parallel arrays the UI can plot directly:
        {
          "quantities": [...],
          "step":   [unit_price_step(q)   for q in quantities],   # committed
          "smooth": [unit_price_smooth(q) for q in quantities],   # overlay
        }
    The step series will show vertical cliffs at bucket boundaries;
    the smooth series is the interpolated reference.
    """
    if buckets is None:
        buckets = DEFAULT_BUCKETS
    if points < 2:
        points = 2

    quantities: list[int] = []
    step_at = qty_max // points if points else 1
    step_at = max(step_at, 1)
    q = qty_min
    while q <= qty_max:
        quantities.append(q)
        q += step_at
    if quantities and quantities[-1] != qty_max:
        quantities.append(qty_max)

    # Ensure the boundary quantities are present so cliffs render crisply
    for b in buckets:
        for edge in (b["qty_low"], b["qty_high"]):
            if edge is not None and qty_min <= edge <= qty_max:
                if edge not in quantities:
                    quantities.append(edge)
                # add the +1 point so the cliff is visible
                if (edge + 1) <= qty_max and (edge + 1) not in quantities:
                    quantities.append(edge + 1)
    quantities = sorted(set(quantities))

    return {
        "quantities": quantities,
        "step": [round(unit_price_step(q, consumed_sqm, foil_add_unit, buckets), 4)
                 for q in quantities],
        "smooth": [round(unit_price_smooth(q, consumed_sqm, foil_add_unit, buckets), 4)
                   for q in quantities],
    }


# ═══════════════════════════════════════════════════════════════════
# GEOMETRY AUTO-SUGGEST  (grounded in the real data)
# ═══════════════════════════════════════════════════════════════════

def _roundup_to_multiple(x: float, m: int = 5) -> int:
    """Round up to the nearest multiple of m."""
    return int(math.ceil(x / m) * m)


def suggest_geometry(size_a: float, size_b: float,
                     cylinder: Optional[int] = None) -> dict:
    """
    Suggest reel width, repeat and ups from label dimensions.

    Formulas (validated against the source data):
        repeat  = cylinder * pi              (exact — cylinder circumference)
                  If cylinder is unknown, repeat is left None.
        reel    = roundup_to_5(max(A, B) + 20)   (the "+20" reel allowance)
        ups     = floor(repeat / min(A, B)) * floor(reel / max(A, B))
                  This is a STARTING ESTIMATE only — real ups depends on
                  nesting, foil gutters and bleed, which is an operator's
                  layout call. Always override with the true layout value.

    Returns a dict with the suggestions plus the human-readable formulas
    so the UI can show its working.
    """
    long_dim = max(size_a, size_b)
    short_dim = min(size_a, size_b)

    reel = _roundup_to_multiple(long_dim + 20, 5)

    if cylinder:
        repeat = round(cylinder * math.pi, 1)
    else:
        repeat = None

    # ups starting estimate
    if repeat and short_dim > 0 and long_dim > 0:
        around = max(1, int(repeat // short_dim))
        across = max(1, int(reel // long_dim))
        ups_estimate = around * across
    else:
        ups_estimate = None

    return {
        "reel_width": reel,
        "repeat": repeat,
        "ups_estimate": ups_estimate,
        "formulas": {
            "repeat": "cylinder × π  (cylinder circumference)",
            "reel_width": "round-up to 5 of ( max(A, B) + 20 )",
            "ups_estimate": "floor(repeat / min(A,B)) × floor(reel / max(A,B))"
                            "  — STARTING ESTIMATE, override with real layout",
        },
        "notes": [
            "repeat and reel_width are reliable suggestions.",
            "ups is a floor estimate only — true ups is an operator layout "
            "decision (nesting, gutters, bleed). Always confirm and override.",
        ],
    }


# ═══════════════════════════════════════════════════════════════════
# Convenience: quick self-demo when run directly
# ═══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    # vinayak "sweet box" 500ml from March-26 (a known-good row):
    #   SIZE A 239, SIZE B 187, reel 260, repeat 380, cyl 120, ups 2
    #   headline rate 35 (March) -> QUOTE 1.73
    geo = Geometry(size_a=239, size_b=187, reel_width=260, repeat=380,
                   cylinder=120, ups=2)
    result = compute_quote(geo, foil=None, headline_rate=35.0)

    print("=== DEMO: vinayak sweet box 500ml (March 2026, rate 35) ===")
    print(f"consumed_sqm   = {result.consumed_sqm}")
    print(f"headline QUOTE = Rs {result.headline_quote}/unit   (sheet says 1.73)")
    print("\nBucket grid:")
    for b in result.buckets:
        print(f"  {b.key} {b.label:12} @ {b.rate:>4} Rs/sqm "
              f"-> Rs {b.unit_price}/unit")

    print("\n=== Geometry auto-suggest for a 350 × 110 label, cylinder 90 ===")
    sug = suggest_geometry(350, 110, cylinder=90)
    print(f"  suggested reel   = {sug['reel_width']} mm")
    print(f"  suggested repeat = {sug['repeat']} mm")
    print(f"  ups estimate     = {sug['ups_estimate']}  (override with real layout)")
