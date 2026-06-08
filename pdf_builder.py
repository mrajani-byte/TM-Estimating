"""
TM Printers — PDF Estimate Builder (Module 6)
==============================================

Generates a branded, one-page estimate PDF in INR, modelled on the
Calyx estimate layout: header + estimate meta, a spec block in two
columns, the volume pricing grid (the four buckets, with unit price and
order total per tier), and a disclaimer footer.

Pure function: takes a dict of quote data, returns PDF bytes. The
Streamlit app hands it the saved QuoteRecord fields and offers the
bytes as a one-click download.

Note (per the pdf skill): ReportLab's built-in fonts lack Unicode
sub/superscript glyphs, so any such markup uses <sub>/<super> tags,
never the Unicode characters. The rupee sign (Rs / INR) is written as
"Rs " to avoid font-glyph issues across environments.
"""

from __future__ import annotations

import io
import os
from datetime import date

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_RIGHT, TA_CENTER, TA_LEFT
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable, Image,
)

# Logo: looked up next to this file so it works regardless of CWD.
LOGO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tm_logo.png")


# Brand palette
TM_DARK = colors.HexColor("#0f3d3e")    # deep teal
TM_ACCENT = colors.HexColor("#d97706")  # amber
TM_GREY = colors.HexColor("#6b7280")
TM_LIGHT = colors.HexColor("#e8f3f1")
TM_LINE = colors.HexColor("#d1d5db")


def _styles():
    ss = getSampleStyleSheet()
    out = {}
    out["title"] = ParagraphStyle(
        "tm_title", parent=ss["Title"], fontName="Helvetica-Bold",
        fontSize=26, textColor=TM_DARK, alignment=TA_RIGHT, spaceAfter=0)
    out["brand"] = ParagraphStyle(
        "tm_brand", parent=ss["Normal"], fontName="Helvetica-Bold",
        fontSize=13, textColor=TM_DARK, leading=15)
    out["addr"] = ParagraphStyle(
        "tm_addr", parent=ss["Normal"], fontName="Helvetica",
        fontSize=8.5, textColor=TM_GREY, leading=12)
    out["meta_lbl"] = ParagraphStyle(
        "tm_meta_lbl", parent=ss["Normal"], fontName="Helvetica-Bold",
        fontSize=8.5, textColor=TM_DARK, alignment=TA_RIGHT, leading=13)
    out["meta_val"] = ParagraphStyle(
        "tm_meta_val", parent=ss["Normal"], fontName="Helvetica",
        fontSize=8.5, textColor=colors.black, leading=13)
    out["section"] = ParagraphStyle(
        "tm_section", parent=ss["Normal"], fontName="Helvetica-Bold",
        fontSize=11, textColor=TM_DARK, spaceBefore=4, spaceAfter=6)
    out["spec_lbl"] = ParagraphStyle(
        "tm_spec_lbl", parent=ss["Normal"], fontName="Helvetica-Bold",
        fontSize=8.5, textColor=TM_DARK, leading=13)
    out["spec_val"] = ParagraphStyle(
        "tm_spec_val", parent=ss["Normal"], fontName="Helvetica",
        fontSize=8.5, textColor=colors.black, leading=13)
    out["disc"] = ParagraphStyle(
        "tm_disc", parent=ss["Normal"], fontName="Helvetica-Oblique",
        fontSize=7.5, textColor=TM_GREY, leading=10, spaceAfter=4)
    out["big"] = ParagraphStyle(
        "tm_big", parent=ss["Normal"], fontName="Helvetica-Bold",
        fontSize=14, textColor=TM_DARK)
    return out


def _logo_flowable(S):
    """Return the TM Printers logo image, or a text wordmark fallback if
    the image file is missing (so the PDF never fails to build).
    """
    if os.path.exists(LOGO_PATH):
        # Scale to a tidy header height, preserving aspect ratio.
        # Native logo is 216 x 233 (w x h).
        target_h = 20 * mm
        aspect = 216 / 233
        img = Image(LOGO_PATH, width=target_h * aspect, height=target_h)
        img.hAlign = "LEFT"
        return img
    # Fallback wordmark
    return Paragraph(
        '<font color="#1a1a1a" size="13"><b>TM</b></font>'
        '<font color="#6b7280" size="9"> PRINTERS</font>',
        S["brand"])


def build_estimate_pdf(q: dict) -> bytes:
    """
    Build the estimate PDF and return its bytes.

    Expected keys in q (all optional unless noted):
        quote_no (req), customer, product, specs, variant_type,
        size_a, size_b, reel_width, repeat, cylinder, ups,
        foil_a, foil_b,
        headline_rate, foil_rate, rate_set_version,
        consumed_sqm, headline_quote (req),
        buckets: list of dicts with key,label,rate,unit_price
        issued (date str), lead_time, rep
    """
    S = _styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=16 * mm,
        title=f"TM Estimate {q.get('quote_no','')}",
    )
    story = []

    # ── Header: logo/address (left) + ESTIMATE title + meta (right) ──
    addr = Paragraph(
        "<b>TM Printers</b> &nbsp;·&nbsp; In-Mould Label Division<br/>"
        "sales@tmprinters.example &nbsp;·&nbsp; +91 00000 00000",
        S["addr"])
    left_stack = Table([[_logo_flowable(S)], [Spacer(1, 8)], [addr]],
                       colWidths=[85 * mm])
    left_stack.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))

    issued = q.get("issued") or date.today().strftime("%d %b %Y")
    meta_rows = [
        [Paragraph("Estimate No:", S["meta_lbl"]),
         Paragraph(str(q.get("quote_no", "")), S["meta_val"])],
        [Paragraph("Issued:", S["meta_lbl"]),
         Paragraph(issued, S["meta_val"])],
        [Paragraph("Customer:", S["meta_lbl"]),
         Paragraph(str(q.get("customer", "") or "—"), S["meta_val"])],
        [Paragraph("Prepared by:", S["meta_lbl"]),
         Paragraph(str(q.get("rep", "") or "TM Sales"), S["meta_val"])],
        [Paragraph("Lead time:", S["meta_lbl"]),
         Paragraph(str(q.get("lead_time", "") or "TBD"), S["meta_val"])],
        [Paragraph("Rate version:", S["meta_lbl"]),
         Paragraph(f"v{q.get('rate_set_version','—')} "
                   f"(Rs {q.get('headline_rate','')}/sqm)", S["meta_val"])],
    ]
    meta_tbl = Table(meta_rows, colWidths=[28 * mm, 35 * mm])
    meta_tbl.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))

    title_stack = Table([[Paragraph("ESTIMATE", S["title"])], [Spacer(1, 6)],
                         [meta_tbl]], colWidths=[63 * mm])
    title_stack.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))

    header = Table([[left_stack, title_stack]],
                   colWidths=[100 * mm, 74 * mm])
    header.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(header)
    story.append(Spacer(1, 8))
    story.append(HRFlowable(width="100%", thickness=2.5, color=TM_DARK,
                            spaceBefore=2, spaceAfter=10))

    # ── Product line + spec block ──
    prod_line = (f"{q.get('product','') or 'IML Label'}"
                 + (f" — {q.get('specs','')}" if q.get('specs') else "")
                 + (f"  ({q.get('variant_type')})" if q.get('variant_type') else ""))
    story.append(Paragraph(prod_line, S["section"]))

    def spec(label, value):
        return [Paragraph(label, S["spec_lbl"]), Paragraph(str(value), S["spec_val"])]

    foil_txt = "None"
    if q.get("foil_a") and q.get("foil_b"):
        foil_txt = (f"{q['foil_a']:g} x {q['foil_b']:g} mm "
                    f"@ Rs {q.get('foil_rate','')}/sqm")

    # consumed area shown in cm^2 for readability (use <super> per skill)
    consumed = q.get("consumed_sqm", 0) or 0
    consumed_cm2 = consumed * 1e4

    left_specs = [
        spec("Label size:", f"{q.get('size_a','—'):g} x {q.get('size_b','—'):g} mm"
             if isinstance(q.get('size_a'), (int, float)) else "—"),
        spec("Reel width:", f"{q.get('reel_width','—'):g} mm"
             if isinstance(q.get('reel_width'), (int, float)) else "—"),
        spec("Repeat:", f"{q.get('repeat','—'):g} mm"
             if isinstance(q.get('repeat'), (int, float)) else "—"),
    ]
    right_specs = [
        spec("Cylinder:", f"{q.get('cylinder','—')} teeth"),
        spec("Ups:", f"{q.get('ups','—')}"),
        spec("Foil:", foil_txt),
    ]
    spec_tbl = Table(
        [[Table(left_specs, colWidths=[24 * mm, 56 * mm]),
          Table(right_specs, colWidths=[20 * mm, 54 * mm])]],
        colWidths=[87 * mm, 87 * mm])
    spec_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
    ]))
    for inner in (left_specs, right_specs):
        pass
    story.append(spec_tbl)
    story.append(Paragraph(
        f"Consumed film: {consumed_cm2:.1f} cm<super>2</super>/unit "
        f"({consumed:.6f} sqm)", S["spec_val"]))
    story.append(Spacer(1, 12))

    # ── Pricing grid ──
    story.append(Paragraph("Volume Pricing (INR per unit)", S["section"]))

    buckets = q.get("buckets", [])
    # Header row
    grid_data = [["Bucket", "Quantity", "Rate (Rs/sqm)", "Unit Price (Rs)",
                  "Order Total (Rs)"]]
    # representative quantity per bucket for the "order total" column:
    rep_qty = {"A": 10_000, "B": 50_000, "C": 100_000, "D": 150_000}
    for b in buckets:
        key = b.get("key", "")
        up = b.get("unit_price", 0)
        rq = rep_qty.get(key)
        total = f"{up*rq:,.2f}  (@ {rq:,})" if rq else "—"
        grid_data.append([
            key, b.get("label", ""), f"{b.get('rate',''):g}",
            f"{up:.4f}", total,
        ])

    grid = Table(grid_data, colWidths=[16 * mm, 34 * mm, 32 * mm, 34 * mm, 58 * mm])
    grid.setStyle(TableStyle([
        # header
        ("BACKGROUND", (0, 0), (-1, 0), TM_DARK),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 8.5),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("ALIGN", (0, 0), (1, -1), "LEFT"),
        # body
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 1), (-1, -1), 8.5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, TM_LIGHT]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, TM_LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(grid)
    story.append(Spacer(1, 6))

    # Headline / chosen
    if q.get("chosen_qty"):
        story.append(Paragraph(
            f'<b>Quoted:</b> Rs {q.get("chosen_unit_price",0):.4f}/unit '
            f'at {q["chosen_qty"]:,} units '
            f'= <b>Rs {q.get("chosen_total",0):,.2f}</b>', S["big"]))
    else:
        story.append(Paragraph(
            f'<b>Headline quote:</b> Rs {q.get("headline_quote",0):.4f}/unit',
            S["big"]))

    story.append(Spacer(1, 16))
    story.append(HRFlowable(width="100%", thickness=0.6, color=TM_LINE,
                            spaceAfter=8))

    # ── Disclaimer ──
    disc = [
        "This document is a preliminary estimate provided for budgetary and "
        "planning purposes only. It does not constitute a firm price commitment "
        "or a binding agreement.",
        "A firm quotation will be provided once artwork has been received and "
        "specifications confirmed. Final pricing may vary based on artwork "
        "review, material availability, and order confirmation details.",
        "Quantity variance: a +/- 10% quantity variation is permissible unless "
        "a different amount is specified. Prices are exclusive of applicable taxes.",
        "Thank you for the opportunity to present this estimate.",
    ]
    for d in disc:
        story.append(Paragraph(d, S["disc"]))

    doc.build(story)
    pdf = buf.getvalue()
    buf.close()
    return pdf


# ───────────────────────────────────────────────────────────────────
# Self-demo
# ───────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    from cost_engine import Geometry, compute_quote
    from rates import get_current_rate_set, init_db

    init_db("pdf_demo.db")
    rs = get_current_rate_set("pdf_demo.db")
    geo = Geometry(417.4, 112.3, 440, 406.4, 128, 4)
    res = compute_quote(geo, headline_rate=rs.headline_rate,
                        foil_rate=rs.foil_rate, buckets=rs.buckets_for_engine())

    q = {
        "quote_no": "TM-20260608-0001",
        "customer": "Krisna Kiera", "product": "Ideal", "specs": "1 ltr",
        "variant_type": "round tub",
        "size_a": 417.4, "size_b": 112.3, "reel_width": 440, "repeat": 406.4,
        "cylinder": 128, "ups": 4, "foil_a": 0, "foil_b": 0,
        "headline_rate": rs.headline_rate, "foil_rate": rs.foil_rate,
        "rate_set_version": rs.version,
        "consumed_sqm": res.consumed_sqm,
        "headline_quote": res.headline_quote,
        "buckets": [{"key": b.key, "label": b.label, "rate": b.rate,
                     "unit_price": b.unit_price} for b in res.buckets],
        "chosen_qty": 100_000,
        "chosen_unit_price": res.buckets[2].unit_price,
        "chosen_total": res.buckets[2].unit_price * 100_000,
        "lead_time": "4–5 weeks", "rep": "TM Sales",
    }
    pdf_bytes = build_estimate_pdf(q)
    with open("demo_estimate.pdf", "wb") as f:
        f.write(pdf_bytes)
    print(f"Wrote demo_estimate.pdf ({len(pdf_bytes):,} bytes)")
    import os
    os.remove("pdf_demo.db")
