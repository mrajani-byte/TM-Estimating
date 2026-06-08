"""
TM Printers — Rate Library & Persistence (Module 3)
====================================================

Two responsibilities, one file:

  1. RATE LIBRARY (versioned, dated)
     Every rate the engine needs — headline rate, the four bucket
     rates, the foil rate, and the extra library rates — lives in a
     dated "rate set". When raw-material or overhead costs move, you
     create a NEW rate set (bumping the version) rather than editing
     code or retyping numbers into quotes. The validated history
     (March = 35, Apr–Jun = 38) is seeded as the first two versions.

  2. QUOTE HISTORY
     Every quote is logged with the rate_set_version that produced it.
     That makes old quotes perfectly reproducible: recall a March quote
     and it recomputes at 35; an April quote at 38. Fully auditable.

Storage is a single SQLite file (tm_iml_quotes.db) — zero-dependency,
portable, and enough for this volume. The schema is intentionally simple
and upgrades cleanly to Postgres/Supabase later if multiple people need
to quote concurrently.

This module is the ONLY place that touches the database. The engine
(Module 1) stays pure; the UI (Modules 4–5) calls these functions.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, asdict
from datetime import datetime, date
from typing import Optional


DB_PATH = os.environ.get("TM_IML_DB", "tm_iml_quotes.db")


# ═══════════════════════════════════════════════════════════════════
# RATE SET — the versioned unit of pricing configuration
# ═══════════════════════════════════════════════════════════════════

@dataclass
class RateSet:
    """One dated, versioned snapshot of all pricing rates.

    bucket_rates maps the bucket key (A/B/C/D) to Rs/sqm.
    extra_rates holds non-grid library rates (e.g. 0-1K, blowmoulding).
    """
    version: int
    effective_from: str          # ISO date "YYYY-MM-DD"
    headline_rate: float         # Rs/sqm — drives the committed QUOTE
    foil_rate: float             # Rs/sqm of foil area
    bucket_rates: dict           # {"A":48,"B":42,"C":35,"D":32}
    extra_rates: dict            # {"0-1K":60,"blowmoulding":62}
    note: str = ""               # why this version exists (e.g. "RM +8%")
    created_at: str = ""         # set on save

    def buckets_for_engine(self) -> list[dict]:
        """Return the bucket list in the shape cost_engine expects,
        with this rate set's rates substituted in.
        """
        # Canonical structure (boundaries are fixed; only rates vary)
        layout = [
            ("A", "0 – 10K",    0,       10_000),
            ("B", "10K – 50K",  10_000,  50_000),
            ("C", "50K – 100K", 50_000,  100_000),
            ("D", "100K +",     100_000, None),
        ]
        out = []
        for key, label, lo, hi in layout:
            out.append({
                "key": key, "label": label,
                "qty_low": lo, "qty_high": hi,
                "rate": float(self.bucket_rates.get(key, 0.0)),
            })
        return out


# Seed rate sets from the validated history.
SEED_RATE_SETS = [
    RateSet(
        version=1,
        effective_from="2026-03-01",
        headline_rate=35.0,   # = Bucket C rate (March); headline QUOTE = Bucket C price
        foil_rate=20.0,
        bucket_rates={"A": 48.0, "B": 42.0, "C": 35.0, "D": 32.0},
        extra_rates={"0-1K": 60.0, "blowmoulding": 62.0},
        note="March 2026 rates (A48/B42/C35/D32). Headline = Bucket C (35).",
    ),
    RateSet(
        version=2,
        effective_from="2026-04-01",
        headline_rate=38.0,   # = Bucket C rate; the headline QUOTE is the Bucket C price
        foil_rate=20.0,
        bucket_rates={"A": 52.0, "B": 45.0, "C": 38.0, "D": 35.0},
        extra_rates={"0-1K": 60.0, "blowmoulding": 62.0},
        note="Current rates Apr–Jun 2026 (A52/B45/C38/D35). Headline = Bucket C (38).",
    ),
]


# ═══════════════════════════════════════════════════════════════════
# QUOTE RECORD — what we log for every quote
# ═══════════════════════════════════════════════════════════════════

@dataclass
class QuoteRecord:
    """A logged quote. id and created_at are assigned on save."""
    quote_no: str                # human-readable, e.g. TM-20260608-0001
    customer: str
    product: str
    specs: str                   # free text, e.g. "500ml", "1ltr SQ"
    variant_type: str            # e.g. "with foil tub"
    # geometry
    size_a: float
    size_b: float
    reel_width: float
    repeat: float
    cylinder: int
    ups: int
    # foil
    foil_a: float
    foil_b: float
    # pricing snapshot
    rate_set_version: int        # WHICH rates produced this quote
    headline_rate: float
    foil_rate: float
    consumed_sqm: float
    headline_quote: float        # the committed Rs/unit
    bucket_prices: dict          # {"A":2.37,"B":2.07,"C":1.73,"D":1.58}
    chosen_qty: Optional[int] = None
    chosen_unit_price: Optional[float] = None
    chosen_total: Optional[float] = None
    status: str = "draft"        # draft | sent | won | lost
    id: Optional[int] = None
    created_at: str = ""


# ═══════════════════════════════════════════════════════════════════
# DATABASE
# ═══════════════════════════════════════════════════════════════════

SCHEMA = """
CREATE TABLE IF NOT EXISTS rate_sets (
    version         INTEGER PRIMARY KEY,
    effective_from  TEXT NOT NULL,
    headline_rate   REAL NOT NULL,
    foil_rate       REAL NOT NULL,
    bucket_rates    TEXT NOT NULL,   -- JSON
    extra_rates     TEXT NOT NULL,   -- JSON
    note            TEXT,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quotes (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    quote_no          TEXT UNIQUE NOT NULL,
    customer          TEXT,
    product           TEXT,
    specs             TEXT,
    variant_type      TEXT,
    size_a            REAL,
    size_b            REAL,
    reel_width        REAL,
    repeat            REAL,
    cylinder          INTEGER,
    ups               INTEGER,
    foil_a            REAL,
    foil_b            REAL,
    rate_set_version  INTEGER NOT NULL,
    headline_rate     REAL,
    foil_rate         REAL,
    consumed_sqm      REAL,
    headline_quote    REAL,
    bucket_prices     TEXT,          -- JSON
    chosen_qty        INTEGER,
    chosen_unit_price REAL,
    chosen_total      REAL,
    status            TEXT DEFAULT 'draft',
    created_at        TEXT NOT NULL,
    FOREIGN KEY (rate_set_version) REFERENCES rate_sets(version)
);

CREATE INDEX IF NOT EXISTS idx_quotes_customer ON quotes(customer);
CREATE INDEX IF NOT EXISTS idx_quotes_created  ON quotes(created_at);
"""


@contextmanager
def _conn(db_path: str = DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: str = DB_PATH, seed: bool = True) -> None:
    """Create tables if needed and seed the validated rate history."""
    with _conn(db_path) as conn:
        conn.executescript(SCHEMA)
        if seed:
            existing = conn.execute("SELECT COUNT(*) AS n FROM rate_sets").fetchone()["n"]
            if existing == 0:
                for rs in SEED_RATE_SETS:
                    rs.created_at = datetime.now().isoformat(timespec="seconds")
                    conn.execute(
                        """INSERT INTO rate_sets
                           (version, effective_from, headline_rate, foil_rate,
                            bucket_rates, extra_rates, note, created_at)
                           VALUES (?,?,?,?,?,?,?,?)""",
                        (rs.version, rs.effective_from, rs.headline_rate, rs.foil_rate,
                         json.dumps(rs.bucket_rates), json.dumps(rs.extra_rates),
                         rs.note, rs.created_at),
                    )


# ── Rate set CRUD ──────────────────────────────────────────────────

def _row_to_rateset(row: sqlite3.Row) -> RateSet:
    return RateSet(
        version=row["version"],
        effective_from=row["effective_from"],
        headline_rate=row["headline_rate"],
        foil_rate=row["foil_rate"],
        bucket_rates=json.loads(row["bucket_rates"]),
        extra_rates=json.loads(row["extra_rates"]),
        note=row["note"] or "",
        created_at=row["created_at"],
    )


def list_rate_sets(db_path: str = DB_PATH) -> list[RateSet]:
    with _conn(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM rate_sets ORDER BY version DESC"
        ).fetchall()
    return [_row_to_rateset(r) for r in rows]


def get_rate_set(version: int, db_path: str = DB_PATH) -> Optional[RateSet]:
    with _conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM rate_sets WHERE version = ?", (version,)
        ).fetchone()
    return _row_to_rateset(row) if row else None


def get_current_rate_set(db_path: str = DB_PATH) -> Optional[RateSet]:
    """The newest rate set — what new quotes use by default."""
    with _conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM rate_sets ORDER BY version DESC LIMIT 1"
        ).fetchone()
    return _row_to_rateset(row) if row else None


def add_rate_set(headline_rate: float, foil_rate: float,
                 bucket_rates: dict, extra_rates: dict,
                 note: str = "", effective_from: Optional[str] = None,
                 db_path: str = DB_PATH) -> RateSet:
    """Create a NEW rate set version. This is how a rate change is made:
    never edit an old version, always add a new one — so every past
    quote stays reproducible at the rates that made it.
    """
    with _conn(db_path) as conn:
        max_v = conn.execute(
            "SELECT COALESCE(MAX(version), 0) AS m FROM rate_sets"
        ).fetchone()["m"]
        new_v = max_v + 1
        now = datetime.now().isoformat(timespec="seconds")
        eff = effective_from or date.today().isoformat()
        conn.execute(
            """INSERT INTO rate_sets
               (version, effective_from, headline_rate, foil_rate,
                bucket_rates, extra_rates, note, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (new_v, eff, headline_rate, foil_rate,
             json.dumps(bucket_rates), json.dumps(extra_rates), note, now),
        )
    return RateSet(new_v, eff, headline_rate, foil_rate,
                   bucket_rates, extra_rates, note, now)


# ── Quote logging ──────────────────────────────────────────────────

def next_quote_no(db_path: str = DB_PATH) -> str:
    """Generate a human-readable quote number: TM-YYYYMMDD-NNNN."""
    today = date.today().strftime("%Y%m%d")
    prefix = f"TM-{today}-"
    with _conn(db_path) as conn:
        row = conn.execute(
            "SELECT quote_no FROM quotes WHERE quote_no LIKE ? "
            "ORDER BY quote_no DESC LIMIT 1", (prefix + "%",)
        ).fetchone()
    seq = (int(row["quote_no"].split("-")[-1]) + 1) if row else 1
    return f"{prefix}{seq:04d}"


def save_quote(rec: QuoteRecord, db_path: str = DB_PATH) -> QuoteRecord:
    """Persist a quote with its rate-set version stamp."""
    rec.created_at = datetime.now().isoformat(timespec="seconds")
    with _conn(db_path) as conn:
        cur = conn.execute(
            """INSERT INTO quotes
               (quote_no, customer, product, specs, variant_type,
                size_a, size_b, reel_width, repeat, cylinder, ups,
                foil_a, foil_b, rate_set_version, headline_rate, foil_rate,
                consumed_sqm, headline_quote, bucket_prices,
                chosen_qty, chosen_unit_price, chosen_total, status, created_at)
               VALUES (?,?,?,?,?, ?,?,?,?,?,?, ?,?,?,?,?, ?,?,?, ?,?,?,?,?)""",
            (rec.quote_no, rec.customer, rec.product, rec.specs, rec.variant_type,
             rec.size_a, rec.size_b, rec.reel_width, rec.repeat, rec.cylinder, rec.ups,
             rec.foil_a, rec.foil_b, rec.rate_set_version, rec.headline_rate, rec.foil_rate,
             rec.consumed_sqm, rec.headline_quote, json.dumps(rec.bucket_prices),
             rec.chosen_qty, rec.chosen_unit_price, rec.chosen_total,
             rec.status, rec.created_at),
        )
        rec.id = cur.lastrowid
    return rec


def _row_to_quote(row: sqlite3.Row) -> QuoteRecord:
    return QuoteRecord(
        id=row["id"], quote_no=row["quote_no"], customer=row["customer"],
        product=row["product"], specs=row["specs"], variant_type=row["variant_type"],
        size_a=row["size_a"], size_b=row["size_b"], reel_width=row["reel_width"],
        repeat=row["repeat"], cylinder=row["cylinder"], ups=row["ups"],
        foil_a=row["foil_a"], foil_b=row["foil_b"],
        rate_set_version=row["rate_set_version"], headline_rate=row["headline_rate"],
        foil_rate=row["foil_rate"], consumed_sqm=row["consumed_sqm"],
        headline_quote=row["headline_quote"],
        bucket_prices=json.loads(row["bucket_prices"]) if row["bucket_prices"] else {},
        chosen_qty=row["chosen_qty"], chosen_unit_price=row["chosen_unit_price"],
        chosen_total=row["chosen_total"], status=row["status"],
        created_at=row["created_at"],
    )


def list_quotes(limit: int = 200, customer: Optional[str] = None,
                db_path: str = DB_PATH) -> list[QuoteRecord]:
    q = "SELECT * FROM quotes"
    params: list = []
    if customer:
        q += " WHERE customer LIKE ?"
        params.append(f"%{customer}%")
    q += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    with _conn(db_path) as conn:
        rows = conn.execute(q, params).fetchall()
    return [_row_to_quote(r) for r in rows]


def get_quote(quote_no: str, db_path: str = DB_PATH) -> Optional[QuoteRecord]:
    with _conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM quotes WHERE quote_no = ?", (quote_no,)
        ).fetchone()
    return _row_to_quote(row) if row else None


def update_quote_status(quote_no: str, status: str, db_path: str = DB_PATH) -> None:
    with _conn(db_path) as conn:
        conn.execute("UPDATE quotes SET status = ? WHERE quote_no = ?",
                     (status, quote_no))


def delete_quote(quote_no: str, db_path: str = DB_PATH) -> None:
    with _conn(db_path) as conn:
        conn.execute("DELETE FROM quotes WHERE quote_no = ?", (quote_no,))


def quote_stats(db_path: str = DB_PATH) -> dict:
    """Aggregate counts by status, for the History dashboard."""
    with _conn(db_path) as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS n FROM quotes GROUP BY status"
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) AS n FROM quotes").fetchone()["n"]
    by_status = {r["status"]: r["n"] for r in rows}
    won = by_status.get("won", 0)
    lost = by_status.get("lost", 0)
    decided = won + lost
    win_rate = (100.0 * won / decided) if decided else None
    return {
        "total": total,
        "by_status": by_status,
        "won": won,
        "lost": lost,
        "win_rate": win_rate,
    }


# ═══════════════════════════════════════════════════════════════════
# Self-demo
# ═══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    # Use a throwaway DB so the demo never touches a real one
    demo_db = "demo_tm_iml.db"
    if os.path.exists(demo_db):
        os.remove(demo_db)

    print("=== Module 3 demo ===")
    init_db(demo_db)

    print("\nSeeded rate sets (newest first):")
    for rs in list_rate_sets(demo_db):
        print(f"  v{rs.version}  from {rs.effective_from}  "
              f"headline {rs.headline_rate}  foil {rs.foil_rate}  — {rs.note}")

    cur = get_current_rate_set(demo_db)
    print(f"\nCurrent rate set for new quotes: v{cur.version} (headline {cur.headline_rate})")

    # Tie it to the engine: compute a quote using the current rate set
    from cost_engine import Geometry, compute_quote
    geo = Geometry(size_a=239, size_b=187, reel_width=260, repeat=380,
                   cylinder=120, ups=2)
    res = compute_quote(geo, foil=None,
                        headline_rate=cur.headline_rate,
                        foil_rate=cur.foil_rate,
                        buckets=cur.buckets_for_engine())
    print(f"  -> engine QUOTE at v{cur.version} (rate {cur.headline_rate}): "
          f"Rs {res.headline_quote}/unit")

    # Log it
    qno = next_quote_no(demo_db)
    rec = QuoteRecord(
        quote_no=qno, customer="vinayak", product="sweet box", specs="500ml",
        variant_type="", size_a=239, size_b=187, reel_width=260, repeat=380,
        cylinder=120, ups=2, foil_a=0, foil_b=0,
        rate_set_version=cur.version, headline_rate=cur.headline_rate,
        foil_rate=cur.foil_rate, consumed_sqm=res.consumed_sqm,
        headline_quote=res.headline_quote,
        bucket_prices={b.key: b.unit_price for b in res.buckets},
        chosen_qty=100_000,
    )
    saved = save_quote(rec, demo_db)
    print(f"\nLogged quote {saved.quote_no} (id {saved.id}), "
          f"stamped rate_set v{saved.rate_set_version}")

    # Simulate a rate change (RM moved): add v3
    add_rate_set(headline_rate=40.0, foil_rate=22.0,
                 bucket_rates={"A": 50.0, "B": 44.0, "C": 37.0, "D": 34.0},
                 extra_rates={"0-1K": 62.0, "blowmoulding": 64.0},
                 note="RM +5%, foil +10% (demo).", db_path=demo_db)
    print(f"\nAdded v3 (rate 40). Current is now "
          f"v{get_current_rate_set(demo_db).version}.")
    print(f"But quote {qno} still reproduces at its stamped "
          f"v{get_quote(qno, demo_db).rate_set_version} — old quotes stay faithful.")

    os.remove(demo_db)
    print("\n(demo DB cleaned up)")
