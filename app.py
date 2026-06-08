"""
TM Printers — IML Quoting System (Streamlit app)
=================================================

Module 4: Quote Builder + Cost Curve tabs.
(Modules 5 & 6 add Rate Manager, History and PDF export — placeholders
 are left in the tab strip so the layout is stable as they land.)

Run:
    pip install -r requirements.txt
    streamlit run app.py

The app is a thin UI layer. All maths comes from cost_engine (Module 1,
validated 212/212) and all rates/persistence from rates (Module 3).
Nothing is computed in the UI itself.
"""

from __future__ import annotations

import math
import pandas as pd
import streamlit as st
import altair as alt

from cost_engine import (
    Geometry, FoilSpec, compute_quote, suggest_geometry, cost_curve,
)
from pdf_builder import build_estimate_pdf
from rates import (
    init_db, get_current_rate_set, list_rate_sets, get_rate_set,
    QuoteRecord, save_quote, next_quote_no,
    add_rate_set, list_quotes, get_quote, update_quote_status,
    delete_quote, quote_stats,
)


# ───────────────────────────────────────────────────────────────────
# Page setup + light branding
# ───────────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="TM Printers — IML Quoting",
    page_icon="🏷️",
    layout="wide",
)

st.markdown(
    """
    <style>
      .block-container { padding-top: 2rem; }
      .tm-title { font-size: 1.7rem; font-weight: 700; letter-spacing: -0.5px;
                  color: #0f3d3e; margin-bottom: 0; }
      .tm-sub   { color: #6b7280; margin-top: 0; font-size: 0.9rem; }
      .tm-quote-big { font-size: 2.4rem; font-weight: 700; color: #0f3d3e; }
      .tm-rate-pill { background:#e8f3f1; color:#0f3d3e; padding:2px 10px;
                      border-radius:12px; font-size:0.8rem; font-weight:600; }
      div[data-testid="stMetricValue"] { font-size: 1.4rem; }
    </style>
    """,
    unsafe_allow_html=True,
)

# Initialise DB (creates tables + seeds the validated 35→38 history once)
init_db()


# ───────────────────────────────────────────────────────────────────
# Header
# ───────────────────────────────────────────────────────────────────

current = get_current_rate_set()

col_a, col_b = st.columns([3, 1])
with col_a:
    st.markdown('<p class="tm-title">TM Printers — IML Label Quoting</p>',
                unsafe_allow_html=True)
    st.markdown('<p class="tm-sub">In-house deterministic costing · '
                'faithful replication of the IML quote model</p>',
                unsafe_allow_html=True)
with col_b:
    if current:
        st.markdown(
            f'<div style="text-align:right;margin-top:8px;">'
            f'<span class="tm-rate-pill">Active rates: v{current.version} · '
            f'headline ₹{current.headline_rate:g}/sqm (Bucket C)</span></div>',
            unsafe_allow_html=True,
        )

st.divider()


# ───────────────────────────────────────────────────────────────────
# Tabs
# ───────────────────────────────────────────────────────────────────

tab_quote, tab_curve, tab_rates, tab_history = st.tabs(
    ["📝 Quote Builder", "📈 Cost Curve", "⚙️ Rate Manager", "🗂️ History"]
)


# ===================================================================
# TAB 1 — QUOTE BUILDER
# ===================================================================

with tab_quote:
    if not current:
        st.error("No rate set found. Something went wrong seeding the database.")
        st.stop()

    # --- Rate-set selector (default: current) ---
    rate_sets = list_rate_sets()
    rs_labels = {
        f"v{rs.version} · ₹{rs.headline_rate:g} · from {rs.effective_from}"
        f"{'  (current)' if rs.version == current.version else ''}": rs.version
        for rs in rate_sets
    }
    left, right = st.columns([2, 1])
    with right:
        chosen_label = st.selectbox(
            "Rate set", list(rs_labels.keys()), index=0,
            help="New quotes default to the current (newest) rates. "
                 "Pick an older version to reproduce a past quote exactly.",
        )
        active = get_rate_set(rs_labels[chosen_label])
        if active.note:
            st.caption(active.note)

    # --- Customer / product ---
    with left:
        c1, c2 = st.columns(2)
        customer = c1.text_input("Customer name", placeholder="e.g. Srinidhi")
        product = c2.text_input("Product name", placeholder="e.g. 750 Round")
        c3, c4 = st.columns(2)
        specs = c3.text_input("Specs", placeholder="e.g. 500ml / TUB / 1ltr SQ")
        variant = c4.text_input("Variant type", placeholder="e.g. with foil tub")

    st.markdown("##### Label dimensions")
    d1, d2, d3 = st.columns(3)
    size_a = d1.number_input("Size A (mm)", min_value=0.0, value=350.0, step=1.0)
    size_b = d2.number_input("Size B (mm)", min_value=0.0, value=110.0, step=1.0)
    cylinder = d3.number_input("Cylinder (teeth)", min_value=0, value=90, step=1)

    # --- Geometry auto-suggest ---
    sug = suggest_geometry(size_a, size_b, cylinder if cylinder else None)
    with st.expander("📐 Geometry — suggested values (override as needed)", expanded=True):
        st.caption(
            "Suggestions are derived from the dimensions. **Repeat and reel "
            "are reliable; ups is a starting estimate** — always confirm it "
            "against the real press layout."
        )
        fcol1, fcol2, fcol3 = st.columns(3)
        fcol1.markdown(f"**Repeat** = cylinder × π → **{sug['repeat'] or '—'} mm**")
        fcol2.markdown(f"**Reel** = ⌈max(A,B)+20⌉₅ → **{sug['reel_width']} mm**")
        fcol3.markdown(f"**ups (est.)** = "
                       f"⌊rep/min(A,B)⌋ × ⌊reel/max(A,B)⌋ → "
                       f"**{sug['ups_estimate'] or '—'}**")

    g1, g2, g3 = st.columns(3)
    reel_width = g1.number_input(
        "Reel width (mm)", min_value=0.0,
        value=float(sug["reel_width"]), step=1.0,
        help="Suggested from max(A,B)+20, rounded up to 5. Override freely.")
    repeat = g2.number_input(
        "Repeat (mm)", min_value=0.0,
        value=float(sug["repeat"] or 0.0), step=0.1,
        help="Suggested = cylinder × π (circumference).")
    ups = g3.number_input(
        "Ups", min_value=1,
        value=int(sug["ups_estimate"] or 1), step=1,
        help="STARTING ESTIMATE — true ups is an operator layout decision. "
             "Confirm against the real press layout.")

    # --- Foil ---
    st.markdown("##### Foil (optional)")
    has_foil = st.checkbox("This label has foil")
    foil_a = foil_b = 0.0
    if has_foil:
        fa, fb = st.columns(2)
        foil_a = fa.number_input("Foil area A (mm)", min_value=0.0, value=0.0, step=1.0)
        foil_b = fb.number_input("Foil area B (mm)", min_value=0.0, value=0.0, step=1.0)

    st.divider()

    # --- Compute ---
    try:
        geo = Geometry(size_a=size_a, size_b=size_b, reel_width=reel_width,
                       repeat=repeat, cylinder=int(cylinder), ups=int(ups))
        foil = FoilSpec(foil_a=foil_a, foil_b=foil_b) if has_foil else None
        result = compute_quote(
            geo, foil=foil,
            headline_rate=active.headline_rate,
            foil_rate=active.foil_rate,
            buckets=active.buckets_for_engine(),
        )
        compute_ok = True
    except (ValueError, ZeroDivisionError) as e:
        st.error(f"Cannot compute: {e}")
        compute_ok = False

    if compute_ok:
        # Headline figures
        h1, h2, h3 = st.columns([1.3, 1, 1])
        with h1:
            st.markdown("**Headline quote** (committed)")
            st.markdown(
                f'<div class="tm-quote-big">₹{result.headline_quote:.4f}'
                f'<span style="font-size:1rem;color:#6b7280;">/unit</span></div>',
                unsafe_allow_html=True,
            )
            st.caption(f"= label ₹{result.headline_label_rate:.4f}"
                       + (f" + foil ₹{result.headline_foil_add:.4f}"
                          if result.headline_foil_add else "")
                       + f"  ·  Bucket C (50–100K) @ ₹{active.bucket_rates.get('C', active.headline_rate):g}/sqm")
        h2.metric("Consumed film", f"{result.consumed_sqm*1e4:.1f} cm²/unit",
                  help=f"{result.consumed_sqm:.6f} sqm = reel×repeat/ups")
        h3.metric("Layout", f"{int(ups)} ups",
                  help="labels per print cycle")

        # Bucket grid
        st.markdown("##### Volume pricing")
        grid = pd.DataFrame([{
            "Bucket": b.key,
            "Quantity": b.label,
            "Rate (₹/sqm)": f"{b.rate:g}",
            "Label (₹)": f"{b.label_rate:.4f}",
            "Foil (₹)": f"{b.foil_add:.4f}" if b.foil_add else "—",
            "Unit price (₹)": f"{b.unit_price:.4f}",
        } for b in result.buckets])
        st.dataframe(grid, hide_index=True, use_container_width=True)

        # Pick a quantity -> total
        st.markdown("##### Total for a specific order")
        q1, q2, q3 = st.columns(3)
        chosen_qty = q1.number_input("Order quantity", min_value=1,
                                     value=100_000, step=1000)
        # Use STEP pricing (committed) for the chosen qty
        from cost_engine import unit_price_step, rate_for_quantity
        foil_add_unit = result.headline_foil_add
        unit_at_qty = unit_price_step(int(chosen_qty), result.consumed_sqm,
                                      foil_add_unit, active.buckets_for_engine())
        applied_rate = rate_for_quantity(int(chosen_qty), active.buckets_for_engine())
        q2.metric("Unit price", f"₹{unit_at_qty:.4f}",
                  help=f"Bucket rate ₹{applied_rate:g}/sqm applies at this qty")
        q3.metric("Order total", f"₹{unit_at_qty*chosen_qty:,.2f}")

        # Save
        st.divider()
        save_col1, save_col2, save_col3 = st.columns([1, 1, 2])
        with save_col1:
            do_save = st.button("💾 Save quote", type="primary",
                                use_container_width=True)

        # Build the PDF payload from the current computation (works
        # whether or not the quote has been saved — uses a draft no.)
        pdf_payload = {
            "quote_no": next_quote_no(),
            "customer": customer, "product": product, "specs": specs,
            "variant_type": variant,
            "size_a": size_a, "size_b": size_b, "reel_width": reel_width,
            "repeat": repeat, "cylinder": int(cylinder), "ups": int(ups),
            "foil_a": foil_a, "foil_b": foil_b,
            "headline_rate": active.headline_rate, "foil_rate": active.foil_rate,
            "rate_set_version": active.version,
            "consumed_sqm": result.consumed_sqm,
            "headline_quote": result.headline_quote,
            "buckets": [{"key": b.key, "label": b.label, "rate": b.rate,
                         "unit_price": b.unit_price} for b in result.buckets],
            "chosen_qty": int(chosen_qty),
            "chosen_unit_price": round(unit_at_qty, 4),
            "chosen_total": round(unit_at_qty * chosen_qty, 2),
        }
        with save_col2:
            try:
                pdf_bytes = build_estimate_pdf(pdf_payload)
                st.download_button(
                    "📄 Download estimate", data=pdf_bytes,
                    file_name=f"{pdf_payload['quote_no']}_estimate.pdf",
                    mime="application/pdf", use_container_width=True,
                )
            except Exception as e:  # noqa: BLE001
                st.caption(f"PDF unavailable: {e}")

        if do_save:
            if not customer:
                st.warning("Enter a customer name before saving.")
            else:
                rec = QuoteRecord(
                    quote_no=next_quote_no(),
                    customer=customer, product=product, specs=specs,
                    variant_type=variant,
                    size_a=size_a, size_b=size_b, reel_width=reel_width,
                    repeat=repeat, cylinder=int(cylinder), ups=int(ups),
                    foil_a=foil_a, foil_b=foil_b,
                    rate_set_version=active.version,
                    headline_rate=active.headline_rate,
                    foil_rate=active.foil_rate,
                    consumed_sqm=result.consumed_sqm,
                    headline_quote=result.headline_quote,
                    bucket_prices={b.key: b.unit_price for b in result.buckets},
                    chosen_qty=int(chosen_qty),
                    chosen_unit_price=round(unit_at_qty, 4),
                    chosen_total=round(unit_at_qty * chosen_qty, 2),
                    status="draft",
                )
                saved = save_quote(rec)
                st.success(f"Saved as **{saved.quote_no}** "
                           f"(rate set v{saved.rate_set_version}). "
                           f"View it in the History tab.")
                # Stash for the Cost Curve tab
                st.session_state["last_curve"] = {
                    "consumed_sqm": result.consumed_sqm,
                    "foil_add_unit": foil_add_unit,
                    "buckets": active.buckets_for_engine(),
                    "label": f"{customer or 'quote'} · {product or specs}",
                }

        # Always stash current computation for the curve tab
        st.session_state["live_curve"] = {
            "consumed_sqm": result.consumed_sqm,
            "foil_add_unit": result.headline_foil_add,
            "buckets": active.buckets_for_engine(),
            "label": f"{customer or 'current'} · {product or specs or 'label'}",
            "chosen_qty": int(chosen_qty),
        }


# ===================================================================
# TAB 2 — COST CURVE  (step for quoting + smooth overlay)
# ===================================================================

with tab_curve:
    st.markdown("##### Cost curve — unit price vs quantity")
    st.caption(
        "**Step line = committed quote** (flat within each volume bucket, "
        "with a cliff at each boundary — this is what you quote). "
        "**Smooth line = marginal-cost reference** (interpolated between "
        "bucket rates, Calyx-style)."
    )

    cdata = st.session_state.get("live_curve")
    if not cdata:
        st.info("Build a quote in the **Quote Builder** tab — its curve "
                "appears here automatically.")
    else:
        cc1, cc2, cc3 = st.columns(3)
        qmin = cc1.number_input("Min quantity", min_value=100, value=1000, step=500)
        qmax = cc2.number_input("Max quantity", min_value=1000, value=200_000,
                                step=5000)
        show_smooth = cc3.checkbox("Show smooth overlay", value=True)

        curve = cost_curve(
            cdata["consumed_sqm"], cdata["foil_add_unit"],
            qty_min=int(qmin), qty_max=int(qmax), points=300,
            buckets=cdata["buckets"],
        )

        df = pd.DataFrame({
            "Quantity": curve["quantities"],
            "Committed (step)": curve["step"],
            "Reference (smooth)": curve["smooth"],
        })

        base = alt.Chart(df).encode(
            x=alt.X("Quantity:Q", title="Order quantity",
                    axis=alt.Axis(format="~s")),
        )
        step_line = base.mark_line(interpolate="step-after", strokeWidth=3,
                                   color="#0f3d3e").encode(
            y=alt.Y("Committed (step):Q", title="Unit price (₹)"),
            tooltip=[alt.Tooltip("Quantity:Q", format=","),
                     alt.Tooltip("Committed (step):Q", format=".4f")],
        )
        layers = [step_line]
        if show_smooth:
            smooth_line = base.mark_line(strokeDash=[5, 4], strokeWidth=2,
                                         color="#d97706").encode(
                y="Reference (smooth):Q",
                tooltip=[alt.Tooltip("Quantity:Q", format=","),
                         alt.Tooltip("Reference (smooth):Q", format=".4f")],
            )
            layers.append(smooth_line)

        # Marker for the chosen quantity
        if cdata.get("chosen_qty"):
            rule = alt.Chart(pd.DataFrame({"q": [cdata["chosen_qty"]]})).mark_rule(
                color="#9ca3af", strokeDash=[2, 2]).encode(x="q:Q")
            layers.append(rule)

        chart = alt.layer(*layers).properties(height=420).interactive()
        st.altair_chart(chart, use_container_width=True)

        st.caption(f"Curve for: {cdata['label']}  ·  "
                   f"consumed {cdata['consumed_sqm']:.6f} sqm/unit"
                   + (f"  ·  foil +₹{cdata['foil_add_unit']:.4f}/unit"
                      if cdata["foil_add_unit"] else ""))

        # The honest commercial note about cliffs
        st.warning(
            "⚠️ **Boundary effect:** because pricing is per-bucket, an order "
            "just over a boundary can cost *less in total* than one just under "
            "it (the whole order moves to the lower rate). The step line shows "
            "this honestly — watch the cliffs at 10K / 50K / 100K.",
            icon="⚠️",
        )


# ===================================================================
# TAB 3 — RATE MANAGER
# ===================================================================

with tab_rates:
    st.markdown("##### Rate sets")
    st.caption(
        "Rates are **versioned, never edited**. When raw-material or "
        "overhead costs move, create a new version — every past quote "
        "keeps reproducing at the rates that made it. New quotes use the "
        "newest version by default."
    )

    rate_sets = list_rate_sets()

    # Table of all versions
    rs_table = pd.DataFrame([{
        "Version": rs.version,
        "Effective from": rs.effective_from,
        "Headline (₹/sqm)": f"{rs.headline_rate:g}",
        "Foil (₹/sqm)": f"{rs.foil_rate:g}",
        "A": f"{rs.bucket_rates.get('A', 0):g}",
        "B": f"{rs.bucket_rates.get('B', 0):g}",
        "C": f"{rs.bucket_rates.get('C', 0):g}",
        "D": f"{rs.bucket_rates.get('D', 0):g}",
        "Note": rs.note,
        "": "← current" if rs.version == current.version else "",
    } for rs in rate_sets])
    st.dataframe(rs_table, hide_index=True, use_container_width=True)

    st.divider()
    st.markdown("##### Create a new rate version")
    st.caption("Pre-filled from the current version. Adjust what changed, "
               "add a note explaining why, and save.")

    base = current  # pre-fill from current
    with st.form("new_rate_set"):
        r1, r2, r3 = st.columns(3)
        new_headline = r1.number_input(
            "Headline rate (₹/sqm)", min_value=0.0,
            value=float(base.headline_rate), step=0.5,
            help="Drives the committed QUOTE.")
        new_foil = r2.number_input(
            "Foil rate (₹/sqm)", min_value=0.0,
            value=float(base.foil_rate), step=0.5)
        eff_from = r3.date_input("Effective from")

        st.markdown("**Bucket rates (₹/sqm)**")
        b1, b2, b3, b4 = st.columns(4)
        rA = b1.number_input("A · 0–10K", min_value=0.0,
                             value=float(base.bucket_rates.get("A", 48)), step=0.5)
        rB = b2.number_input("B · 10K–50K", min_value=0.0,
                             value=float(base.bucket_rates.get("B", 42)), step=0.5)
        rC = b3.number_input("C · 50K–100K", min_value=0.0,
                             value=float(base.bucket_rates.get("C", 35)), step=0.5)
        rD = b4.number_input("D · 100K+", min_value=0.0,
                             value=float(base.bucket_rates.get("D", 32)), step=0.5)

        st.markdown("**Extra library rates (₹/sqm)**")
        e1, e2 = st.columns(2)
        r_low = e1.number_input("0–1K (very low volume)", min_value=0.0,
                                value=float(base.extra_rates.get("0-1K", 60)), step=0.5)
        r_blow = e2.number_input("Blowmoulding", min_value=0.0,
                                 value=float(base.extra_rates.get("blowmoulding", 62)),
                                 step=0.5)

        note = st.text_input("Note (why this version exists)",
                             placeholder="e.g. RM +8%, foil unchanged — effective April")

        submitted = st.form_submit_button("➕ Create new version", type="primary")
        if submitted:
            new_rs = add_rate_set(
                headline_rate=new_headline, foil_rate=new_foil,
                bucket_rates={"A": rA, "B": rB, "C": rC, "D": rD},
                extra_rates={"0-1K": r_low, "blowmoulding": r_blow},
                note=note, effective_from=eff_from.isoformat(),
            )
            st.success(f"Created **v{new_rs.version}** (headline "
                       f"₹{new_rs.headline_rate:g}/sqm). It's now the current "
                       "rate set for new quotes. Reload to see it reflected "
                       "in the header.")


# ===================================================================
# TAB 4 — HISTORY
# ===================================================================

with tab_history:
    stats = quote_stats()

    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Total quotes", stats["total"])
    s2.metric("Won", stats["won"])
    s3.metric("Lost", stats["lost"])
    s4.metric("Win rate",
              f"{stats['win_rate']:.0f}%" if stats["win_rate"] is not None else "—",
              help="Won / (Won + Lost)")

    st.divider()

    f1, f2 = st.columns([2, 1])
    search = f1.text_input("Search by customer", placeholder="e.g. Srinidhi")
    limit = f2.number_input("Show last", min_value=10, value=100, step=10)

    quotes = list_quotes(limit=int(limit), customer=search or None)

    if not quotes:
        st.info("No saved quotes yet. Build and save one in the "
                "**Quote Builder** tab.")
    else:
        hist = pd.DataFrame([{
            "Quote #": q.quote_no,
            "Date": q.created_at[:10],
            "Customer": q.customer,
            "Product": q.product,
            "Specs": q.specs,
            "Quote (₹/unit)": f"{q.headline_quote:.4f}",
            "Order qty": f"{q.chosen_qty:,}" if q.chosen_qty else "—",
            "Order total (₹)": f"{q.chosen_total:,.2f}" if q.chosen_total else "—",
            "Rate v": q.rate_set_version,
            "Status": q.status,
        } for q in quotes])
        st.dataframe(hist, hide_index=True, use_container_width=True)

        st.divider()
        st.markdown("##### Open a quote")
        qno_list = [q.quote_no for q in quotes]
        sel = st.selectbox("Select quote #", qno_list)
        q = get_quote(sel)
        if q:
            d1, d2, d3 = st.columns(3)
            with d1:
                st.markdown(f"**{q.quote_no}**")
                st.caption(f"{q.customer} · {q.product} · {q.specs}"
                           + (f" · {q.variant_type}" if q.variant_type else ""))
                st.markdown(f"Committed quote: **₹{q.headline_quote:.4f}/unit** "
                            f"(rate v{q.rate_set_version}, "
                            f"₹{q.headline_rate:g}/sqm)")
            with d2:
                st.markdown("**Geometry**")
                st.caption(f"A×B: {q.size_a:g}×{q.size_b:g} mm · "
                           f"reel {q.reel_width:g} · repeat {q.repeat:g} · "
                           f"cyl {q.cylinder} · {q.ups} ups")
                if q.foil_a and q.foil_b:
                    st.caption(f"Foil: {q.foil_a:g}×{q.foil_b:g} mm")
            with d3:
                st.markdown("**Bucket prices (₹/unit)**")
                bp = q.bucket_prices or {}
                st.caption(" · ".join(f"{k}: {v:.4f}" for k, v in bp.items()))

            # Status controls
            st.markdown("**Update status**")
            sc1, sc2, sc3, sc4, sc5 = st.columns(5)
            if sc1.button("Mark draft", use_container_width=True):
                update_quote_status(sel, "draft"); st.rerun()
            if sc2.button("Mark sent", use_container_width=True):
                update_quote_status(sel, "sent"); st.rerun()
            if sc3.button("Mark won", use_container_width=True):
                update_quote_status(sel, "won"); st.rerun()
            if sc4.button("Mark lost", use_container_width=True):
                update_quote_status(sel, "lost"); st.rerun()
            if sc5.button("🗑️ Delete", use_container_width=True):
                delete_quote(sel); st.rerun()

            # Recall into the curve tab (recompute at its stamped rate version)
            from cost_engine import Geometry as _G, FoilSpec as _F, compute_quote as _cq
            rs = get_rate_set(q.rate_set_version)
            geo_h = _G(q.size_a, q.size_b, q.reel_width, q.repeat, q.cylinder, q.ups)
            foil_h = _F(q.foil_a, q.foil_b) if (q.foil_a and q.foil_b) else None
            res_h = _cq(geo_h, foil=foil_h, headline_rate=rs.headline_rate,
                        foil_rate=rs.foil_rate, buckets=rs.buckets_for_engine())

            act1, act2 = st.columns(2)
            with act1:
                if st.button("📈 Show this quote's cost curve",
                             use_container_width=True):
                    st.session_state["live_curve"] = {
                        "consumed_sqm": res_h.consumed_sqm,
                        "foil_add_unit": res_h.headline_foil_add,
                        "buckets": rs.buckets_for_engine(),
                        "label": f"{q.quote_no} · {q.customer}",
                        "chosen_qty": q.chosen_qty,
                    }
                    st.success("Loaded — open the **Cost Curve** tab to view it.")
            with act2:
                pdf_h = build_estimate_pdf({
                    "quote_no": q.quote_no, "customer": q.customer,
                    "product": q.product, "specs": q.specs,
                    "variant_type": q.variant_type,
                    "size_a": q.size_a, "size_b": q.size_b,
                    "reel_width": q.reel_width, "repeat": q.repeat,
                    "cylinder": q.cylinder, "ups": q.ups,
                    "foil_a": q.foil_a, "foil_b": q.foil_b,
                    "headline_rate": q.headline_rate, "foil_rate": q.foil_rate,
                    "rate_set_version": q.rate_set_version,
                    "consumed_sqm": q.consumed_sqm,
                    "headline_quote": q.headline_quote,
                    "buckets": [{"key": k, "label": dict(zip(
                        ["A", "B", "C", "D"],
                        ["0 – 10K", "10K – 50K", "50K – 100K", "100K +"]
                    )).get(k, k), "rate": rs.bucket_rates.get(k, 0),
                        "unit_price": v}
                        for k, v in (q.bucket_prices or {}).items()],
                    "chosen_qty": q.chosen_qty,
                    "chosen_unit_price": q.chosen_unit_price,
                    "chosen_total": q.chosen_total,
                })
                st.download_button(
                    "📄 Download estimate", data=pdf_h,
                    file_name=f"{q.quote_no}_estimate.pdf",
                    mime="application/pdf", use_container_width=True)
