"""Generate reports/report.pdf and one-page reports/cfo_memo.pdf from outputs/ only."""

import json
import re
from pathlib import Path

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

PROJECT_ROOT = Path(__file__).resolve().parent
OUTPUTS_DIR = PROJECT_ROOT / "outputs"
REPORTS_DIR = PROJECT_ROOT / "reports"
SQL_DIR = PROJECT_ROOT / "sql"

# Register Windows Segoe UI (full Unicode including Indian Rupee sign ₹ U+20B9)
FONT_REG = "SegoeUI"
FONT_BOLD = "SegoeUI-Bold"
FONT_MONO = "Consolas"
pdfmetrics.registerFont(TTFont(FONT_REG, r"C:\Windows\Fonts\segoeui.ttf"))
pdfmetrics.registerFont(TTFont(FONT_BOLD, r"C:\Windows\Fonts\segoeuib.ttf"))
pdfmetrics.registerFont(TTFont(FONT_MONO, r"C:\Windows\Fonts\consola.ttf"))

LIVE_URL = "https://zippto-night-delivery-8j9mrhc5kbtqfk5tywwq43.streamlit.app/"
NAVY = colors.HexColor("#102A43")
SLATE = colors.HexColor("#334E68")
ACCENT = colors.HexColor("#C81E1E")
BG_LIGHT = colors.HexColor("#F0F4F8")
BG_CALLOUT = colors.HexColor("#FDF2F2")
BORDER = colors.HexColor("#BCCCDC")


def _fmt_inr(val: float, decimals: int = 2) -> str:
    if abs(val) < 10 ** (-decimals) / 2:
        val = 0.0
    sign = "-" if val < 0 else ""
    return f"{sign}₹{abs(val):,.{decimals}f}"


def _make_styles(compact: bool = False) -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()["Normal"]
    if compact:
        return {
            "kicker": ParagraphStyle("kicker", parent=base, fontName=FONT_BOLD, fontSize=8, textColor=ACCENT, spaceAfter=2),
            "title": ParagraphStyle("title", parent=base, fontName=FONT_BOLD, fontSize=17, leading=20, textColor=NAVY, spaceAfter=3),
            "meta": ParagraphStyle("meta", parent=base, fontName=FONT_REG, fontSize=8.5, leading=11, textColor=SLATE, spaceAfter=6),
            "h2": ParagraphStyle("h2", parent=base, fontName=FONT_BOLD, fontSize=10, leading=12.5, textColor=NAVY, spaceBefore=7, spaceAfter=3),
            "body": ParagraphStyle("body", parent=base, fontName=FONT_REG, fontSize=8.6, leading=11.8, textColor=colors.HexColor("#1F2933"), spaceAfter=3.5),
            "bullet": ParagraphStyle("bullet", parent=base, fontName=FONT_REG, fontSize=8.4, leading=11.4, leftIndent=11, firstLineIndent=-7, textColor=colors.HexColor("#1F2933"), spaceAfter=2.2),
            "callout": ParagraphStyle("callout", parent=base, fontName=FONT_REG, fontSize=8.8, leading=12, textColor=NAVY),
            "small": ParagraphStyle("small", parent=base, fontName=FONT_REG, fontSize=7.4, leading=9.5, textColor=SLATE),
            "th": ParagraphStyle("th", parent=base, fontName=FONT_BOLD, fontSize=7.8, leading=9.5, textColor=colors.white),
            "td": ParagraphStyle("td", parent=base, fontName=FONT_REG, fontSize=7.8, leading=9.6, textColor=colors.HexColor("#1F2933")),
            "td_r": ParagraphStyle("td_r", parent=base, fontName=FONT_REG, fontSize=7.8, leading=9.6, alignment=2, textColor=colors.HexColor("#1F2933")),
            "code": ParagraphStyle("code", parent=base, fontName=FONT_MONO, fontSize=6.8, leading=8.5, textColor=colors.HexColor("#102A43")),
        }
    return {
        "kicker": ParagraphStyle("kicker", parent=base, fontName=FONT_BOLD, fontSize=9, textColor=ACCENT, spaceAfter=4),
        "title": ParagraphStyle("title", parent=base, fontName=FONT_BOLD, fontSize=22, leading=26, textColor=NAVY, spaceAfter=6),
        "meta": ParagraphStyle("meta", parent=base, fontName=FONT_REG, fontSize=9.5, leading=13, textColor=SLATE, spaceAfter=10),
        "h2": ParagraphStyle("h2", parent=base, fontName=FONT_BOLD, fontSize=12.5, leading=16, textColor=NAVY, spaceBefore=12, spaceAfter=4),
        "h3": ParagraphStyle("h3", parent=base, fontName=FONT_BOLD, fontSize=10, leading=13, textColor=SLATE, spaceBefore=8, spaceAfter=3),
        "body": ParagraphStyle("body", parent=base, fontName=FONT_REG, fontSize=9.2, leading=13, textColor=colors.HexColor("#1F2933"), spaceAfter=5),
        "bullet": ParagraphStyle("bullet", parent=base, fontName=FONT_REG, fontSize=9.0, leading=12.6, leftIndent=12, firstLineIndent=-8, textColor=colors.HexColor("#1F2933"), spaceAfter=3),
        "callout": ParagraphStyle("callout", parent=base, fontName=FONT_REG, fontSize=9.4, leading=13.2, textColor=NAVY),
        "small": ParagraphStyle("small", parent=base, fontName=FONT_REG, fontSize=7.8, leading=10.5, textColor=SLATE),
        "th": ParagraphStyle("th", parent=base, fontName=FONT_BOLD, fontSize=8.0, leading=10, textColor=colors.white),
        "td": ParagraphStyle("td", parent=base, fontName=FONT_REG, fontSize=8.0, leading=10, textColor=colors.HexColor("#1F2933")),
        "td_r": ParagraphStyle("td_r", parent=base, fontName=FONT_REG, fontSize=8.0, leading=10, alignment=2, textColor=colors.HexColor("#1F2933")),
        "code": ParagraphStyle("code", parent=base, fontName=FONT_MONO, fontSize=6.8, leading=8.6, textColor=colors.HexColor("#102A43")),
    }


def _styled_table(headers, rows, col_widths, styles, right_cols=None, pad_v=4):
    right_cols = right_cols or set()
    data = [[Paragraph(h, styles["th"]) for h in headers]]
    for row in rows:
        data.append([
            Paragraph(str(val), styles["td_r"] if idx in right_cols else styles["td"])
            for idx, val in enumerate(row)
        ])
    t = Table(data, colWidths=col_widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, BG_LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), pad_v),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad_v),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    return t


def _load_data() -> dict:
    return {
        "econ": json.loads((OUTPUTS_DIR / "economics.json").read_text(encoding="utf-8")),
        "exp": json.loads((OUTPUTS_DIR / "experiment.json").read_text(encoding="utf-8")),
        "rob": json.loads((OUTPUTS_DIR / "robustness.json").read_text(encoding="utf-8")),
        "weekly": pd.read_csv(OUTPUTS_DIR / "weekly.csv"),
        "sens": pd.read_csv(OUTPUTS_DIR / "sensitivity.csv"),
        "questions_sql": (SQL_DIR / "questions.sql").read_text(encoding="utf-8"),
    }


def _parse_sql_blocks(questions_sql: str) -> list[tuple[str, str]]:
    blocks = re.split(r"(?m)^(-- Q[^\n]*)\n", questions_sql)
    out = []
    for i in range(1, len(blocks), 2):
        out.append((blocks[i].strip(), blocks[i + 1].strip()))
    return out


def build_cfo_memo(data: dict) -> Path:
    out_path = REPORTS_DIR / "cfo_memo.pdf"
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=11 * mm,
        bottomMargin=10 * mm,
        title="Zippto Night Owl — CFO Memo",
    )
    s = _make_styles(compact=True)
    w = A4[0] - 28 * mm

    econ = data["econ"]
    exp = data["exp"]
    rob = data["rob"]
    nf = exp["metrics"]["night_orders_per_user"]
    vc = exp["metrics"]["var_c_per_user"]
    holm_vc = next(h for h in rob["holm_correction"] if h["outcome"] == "var_c_per_user")
    night_wf = next(r for r in econ["waterfall"] if r["is_night"])
    tr = exp["trend"]
    wk1 = data["weekly"].iloc[0]
    wk8 = data["weekly"].iloc[-1]

    story = [
        Paragraph("DECISION MEMO &nbsp;|&nbsp; ZIPPTO NIGHT OWL", s["kicker"]),
        Paragraph("End the Free Night Delivery Offer; Trial Consolidated Stores With a Stop Rule", s["title"]),
        Paragraph("To: CFO &nbsp;&nbsp;|&nbsp;&nbsp; Date: 26 Dec 2026 &nbsp;&nbsp;|&nbsp;&nbsp; Window: 28 Sep – 22 Nov 2026 (8 post-launch weeks, 4 cities)", s["meta"]),
        HRFlowable(width="100%", thickness=1, color=NAVY, spaceAfter=5),
    ]

    # Decision box (first!)
    decision_box = Table(
        [[Paragraph(
            "<b>DECISION:</b> End the free night delivery offer (given to the test group) and do not roll it out. Replace the current 16-store night footprint "
            "with a <b>proposed 6-week, time-limited trial</b> of fewer consolidated night stores per city and a pre-agreed "
            "stop rule. <i>(Both consolidation and the stop rule are proposals to test, not proven savings.)</i>",
            s["callout"],
        )]],
        colWidths=[w],
    )
    decision_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), BG_CALLOUT),
        ("LINEBEFORE", (0, 0), (0, -1), 3, ACCENT),
        ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#F8B4B4")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story += [decision_box, Spacer(1, 5)]

    # Headline KPI strip
    kpi_tbl = Table(
        [[
            Paragraph(f"<b>{_fmt_inr(night_wf['cm_per_order'])}</b><br/><font size='6.8' color='#334E68'>Night CM / order (day: +₹94.88)</font>", s["callout"]),
            Paragraph(f"<b>{_fmt_inr(econ['night_total_margin_inr']/100000)} lakh</b><br/><font size='6.8' color='#334E68'>8-week night loss ({econ['night_orders']:,} orders)</font>", s["callout"]),
            Paragraph(f"<b>{econ['actual_orders_per_store_night']:.2f} vs {econ['break_even_orders_per_store_night']:.2f}</b><br/><font size='6.8' color='#334E68'>Actual vs break-even / store-night</font>", s["callout"]),
            Paragraph("<b>16 of 16</b><br/><font size='6.8' color='#334E68'>Night stores losing money</font>", s["callout"]),
        ]],
        colWidths=[w / 4] * 4,
    )
    kpi_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), BG_LIGHT),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story += [kpi_tbl, Spacer(1, 4)]

    # Why nights lose money
    story.append(Paragraph("1. Unit Economics: Fixed Store Cost Drives the Loss", s["h2"]))
    story.append(Paragraph(
        f"Before fixed store costs, night orders are positive: variable contribution is <b>+₹13.46 lakh</b> "
        f"(₹{econ['night_var_c_per_order_inr']:.2f}/order). Subtracting the full 896 store-night grid "
        f"(16 stores × 56 nights × ₹2,300 = <b>₹20.61 lakh</b>) leaves <b>{_fmt_inr(econ['night_total_margin_inr'])}</b> "
        f"(<b>-₹7.15 lakh</b> over 8 weeks, or <b>{_fmt_inr(night_wf['cm_per_order'])}/order</b>). "
        f"Even omitting refunds gives -₹21.52/order. <i>Contribution margin is not net profit</i> (excludes overhead, tech, and marketing).",
        s["body"],
    ))
    story.append(Paragraph(
        f"Ending free delivery alone will not fix nights: waived fees total <b>₹3.94 lakh</b> "
        f"(<b>₹{econ['waived_fees_per_night_order_inr']:.2f}</b>/night order). Adding them back with volume held fixed still leaves about -₹10.94/order. "
        f"Closing night service would have avoided the <b>₹7.15 lakh loss</b> over 8 weeks, assuming no other business is lost. "
        f"In single-lever sensitivity, even a <b>-20% store cost</b> (-₹10.32/order), <b>-20% rider cost</b> (-₹12.76/order), "
        f"or <b>+20% night volume</b> (-₹12.66/order) stays negative. Of the scenarios tested, combining <b>-20% store and -20% rider cost</b> reaches roughly <b>+₹1.28/order</b>.",
        s["body"],
    ))

    # Experiment
    story.append(Paragraph("2. Free-Delivery Experiment: Early Lift Faded to Zero", s["h2"]))
    story.append(Paragraph(
        f"Across all <b>42,000 assigned users</b> (SRM p={exp['srm']['p_value']:.3f}; city p={rob['balance']['city']['p_value']:.3f}), "
        f"free delivery increased night orders by <b>+{nf['lift_pct']:.2f}%</b> overall (+{nf['diff']:.4f}/user, 95% CI {nf['ci_low']:.3f} to {nf['ci_high']:.3f}, Holm p=9.97e-10). "
        f"However, the lift faded from <b>+{wk1['lift_pct']:.2f}%</b> (~+37%) in week 1 to <b>{wk8['lift_pct']:.2f}%</b> (~0%) in week 8 "
        f"(clustered trend slope <b>{tr['slope']:.4f}</b>/user/week, p=5.37e-14). "
        f"Day orders showed no measurable change (+{exp['metrics']['day_orders_per_user']['diff']:.4f}/user, p={exp['metrics']['day_orders_per_user']['p_value']:.3f}); "
        f"conversion was not significant (overall p={exp['metrics']['overall_conversion']['p_value']:.2f}, night p={exp['metrics']['night_conversion']['p_value']:.2f}).",
        s["body"],
    ))
    story.append(Paragraph(
        f"<b>Money impact (suggestive):</b> variable contribution per assigned user changed by <b>{_fmt_inr(vc['diff'])}</b> "
        f"(95% CI {_fmt_inr(vc['ci_low'])} to {_fmt_inr(vc['ci_high'])}, raw p={vc['p_value']:.4f}). "
        f"After 6-outcome Holm–Bonferroni correction, adjusted <b>p={holm_vc['holm_p_value']:.3f}</b> — treat this as <b>suggestive</b>, weaker than the frequency lift. "
        f"A small tenure imbalance (-2.95 days, p=0.0088) does not alter the results (HC2 tenure-adjusted: +{rob['tenure_adjusted_ols_hc2']['night_orders_per_user']['coef']:.4f} orders, "
        f"{_fmt_inr(rob['tenure_adjusted_ols_hc2']['var_c_per_user']['coef'])}).",
        s["body"],
    ))

    # Proposed consolidation table
    story.append(Paragraph("3. Proposed Trial: Consolidation Arithmetic &amp; Stop Rule (Proposals)", s["h2"]))
    city_nights = [r for r in econ["by_city"] if r["is_night"]]
    city_nights.sort(key=lambda r: r["orders"], reverse=True)
    cons_rows = []
    for r in city_nights:
        opn = r["orders"] / 56.0
        max_stores = max(0, int(opn // econ["break_even_orders_per_store_night"]))
        cons_rows.append([
            r["city"],
            f"{r['orders']:,}",
            f"{opn:.0f}",
            f"{r['orders_per_store_night']:.2f}",
            f"{_fmt_inr(r['cm_per_order'])}",
            f"{max_stores} of 4",
        ])
    story.append(_styled_table(
        ["City", "8w Orders", "Orders / Night", "Actual / Store-Night", "CM / Order", "Max Stores @ Break-Even*"],
        cons_rows,
        [w * 0.20, w * 0.14, w * 0.15, w * 0.18, w * 0.14, w * 0.19],
        s,
        right_cols={1, 2, 3, 4, 5},
        pad_v=3.2,
    ))
    story.append(Paragraph(
        "*Arithmetic upper bound: floor(city orders per night ÷ 50.14). Assumes <b>zero demand loss</b>. "
        "With 3 stores, <b>Mumbai</b> tolerates only about <b>4.5%</b> demand loss and <b>Bengaluru</b> about <b>17%</b> "
        "(using city-specific var. contrib/order: ₹45.08 Mumbai, ₹46.47 Bengaluru).",
        s["small"],
    ))
    story += [Spacer(1, 2.5)]
    story.append(Paragraph("• <b>Proposal 1 — End the free night delivery offer (given to the test group) and do not roll it out:</b> do not reintroduce it without a new test showing higher contribution per user.", s["bullet"]))
    story.append(Paragraph("• <b>Proposal 2 — Consolidate night stores (6-week trial):</b> Test fewer night stores per city (Bengaluru/Mumbai up to 3 stores; Gurugram/Hyderabad at most 1 store — or suspend if 1 store cannot hit SLA). Pair with a small night fee or basket minimum.", s["bullet"]))
    story.append(Paragraph("• <b>Proposal 3 — Stop rule:</b> Close night service in any city whose consolidated stores remain below break-even (50.14 orders/store-night at current var. contrib) after the 6-week trial.", s["bullet"]))

    # Risks & limitations
    story.append(Paragraph("4. Key Risks &amp; Limitations", s["h2"]))
    story.append(Paragraph("• <b>Untested consolidation assumption:</b> Consolidation assumes night demand moves cleanly to the remaining stores and delivery times hold. <b>Neither is observed in the data</b> — if orders drop or SLAs slip, fewer stores will still lose money. In Gurugram (~94 orders/night) and Hyderabad (~90 orders/night), a single night store would exceed the highest observed single-store single-night load (66 orders), making that <b>untested load</b>.", s["bullet"]))
    story.append(Paragraph("• <b>Short window &amp; no habit withdrawal test:</b> Only 8 post-launch weeks exist and the free-delivery incentive was never removed, so we report an <i>early lift that faded</i> — not that habit formation is impossible.", s["bullet"]))
    story.append(Paragraph("• <b>Descriptive repeat rate &amp; cost scope:</b> 85.72% night repeat has no control group or pre-launch night baseline. Costs reflect only cost_sheet.json and cost_rider_by_hour.csv (contribution margin ≠ net profit).", s["bullet"]))

    doc.build(story)
    return out_path


def build_full_report(data: dict) -> Path:
    out_path = REPORTS_DIR / "report.pdf"
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title="Zippto Night Owl — Analysis Report",
    )
    s = _make_styles(compact=False)
    w = A4[0] - 30 * mm
    econ = data["econ"]
    exp = data["exp"]
    rob = data["rob"]

    story = [
        Spacer(1, 18),
        Paragraph("INDIA AI OPEN &nbsp;|&nbsp; ZIPPTO NIGHT OWL ANALYSIS", s["kicker"]),
        Paragraph("Night Delivery Unit Economics &amp; Free-Delivery Experiment", s["title"]),
        Paragraph(f"Data window: 3 Aug – 22 Nov 2026 (W1–W8 pre-launch, W9–W16 post-launch) &nbsp;|&nbsp; Metrics: DuckDB SQL (<b>sql/</b>) &nbsp;|&nbsp; Live dashboard: <link href='{LIVE_URL}' color='#1D4ED8'>{LIVE_URL}</link>", s["meta"]),
        HRFlowable(width="100%", thickness=1.5, color=NAVY, spaceAfter=12),
        Paragraph("1. Problem Statement", s["h2"]),
        Paragraph(
            "On <b>28 September 2026</b>, Zippto launched late-night delivery (<b>00:00–04:00 IST</b>) across four cities "
            "(Bengaluru, Mumbai, Gurugram, Hyderabad) using 16 night-enabled stores (4 per city), alongside a randomised experiment "
            "giving half of all 42,000 customers free night delivery. This report addresses two questions: "
            "(1) <b>CFO:</b> do nights lose money? (2) <b>Growth:</b> does free night delivery build lasting order frequency?",
            s["body"],
        ),
        Paragraph("2. Executive Summary", s["h2"]),
        Paragraph(
            f"• <b>Unit economics:</b> Night variable contribution is positive (+₹13.46 lakh, ₹{econ['night_var_c_per_order_inr']:.2f}/order), "
            f"but ₹20.61 lakh of fixed store cost (896 store-nights × ₹2,300) creates a <b>-₹7.15 lakh</b> loss "
            f"(<b>-₹24.36/order</b> vs <b>+₹94.88/order</b> day). All <b>16 of 16</b> night stores lose money. Actual volume is "
            f"<b>32.75</b> orders/store-night vs <b>50.14</b> needed to break even.",
            s["bullet"],
        ),
        Paragraph(
            f"• <b>Experiment:</b> Free delivery lifted night orders by <b>+14.85%</b> overall (+0.0966/user, 95% CI 0.067 to 0.126), "
            f"but the lift faded from <b>+36.57%</b> in week 1 to <b>-0.03%</b> in week 8 (clustered trend slope -0.0034/user/week, p=5.37e-14). "
            f"Variable contribution per user changed by <b>-₹7.75</b> (raw p=0.0140, 6-outcome Holm p=0.0559 — suggestive).",
            s["bullet"],
        ),
        Paragraph(
            "• <b>Recommendation:</b> End the free night delivery offer (given to the test group) and do not roll it out. Test consolidated night stores in a time-limited 6-week trial "
            "with a break-even stop rule (both labelled as proposals). Note: <i>contribution margin is not net profit</i>.",
            s["bullet"],
        ),
        Paragraph("3. Data Quality &amp; Cleaning (sql/clean.sql)", s["h2"]),
        _styled_table(
            ["Issue", "Affected Rows", "Fix Applied"],
            [
                ["Raw order rows", "340,249", "Loaded from orders.csv with created_at as VARCHAR"],
                ["Duplicate order_id rows", "3,702 removed (336,547 unique)", "row_number() over order_id ORDER BY source_system (prefers app)"],
                ["Mixed UTC timestamps ('Z')", "102,224 raw rows", "Strip 'Z' and add +330 minutes (IST); leave non-'Z' rows unchanged"],
                ["Non-canonical city spellings", "102,359 raw rows (0 NULL)", "Trim/lowercase map to Bengaluru, Mumbai, Gurugram, Hyderabad"],
                ["Test orders (is_test = true)", "900 unique (917 raw)", "Excluded from refunds and fact"],
                ["Cancelled orders", "8,661 dedup non-test", "Excluded from fact (DELIVERED only)"],
                ["Separate refund rows", "10,005 (₹3,374,553.45; 0 orphan)", "Strip '-R', negate GMV, aggregate, left-join onto delivered orders"],
                ["Store-night grid end date", "896 store-nights (28 Sep–22 Nov)", "Ends at max delivered date (refund rows extend to 23 Nov)"],
                ["Clean delivered orders (fact)", "316,981", "Fixed store_cost pre-allocated once before any filter"],
            ],
            [w * 0.29, w * 0.27, w * 0.44],
            s,
        ),
        PageBreak(),
        Paragraph("4. The 12 Business Questions &amp; SQL (sql/questions.sql)", s["h2"]),
        Paragraph("Every answer below is produced directly by the unchanged queries in <b>sql/questions.sql</b>.", s["body"]),
    ]

    summary_q = [
        ["1", "Delivered orders after cleaning (16w)", "316,981"],
        ["2", "Net GMV by city since launch (ranked)", "Bengaluru ₹32,123,771.74; Mumbai ₹29,164,027.49; Gurugram ₹17,017,372.66; Hyderabad ₹16,815,852.52"],
        ["3", "Night share of orders since launch", "16.89%"],
        ["4", "Average order value (GMV) since launch", "Night ₹475.08 / Day ₹575.30"],
        ["5", "On-time % since launch", "Night 80.31% / Day 66.58%"],
        ["6", "Contribution margin / order since launch", "Night -₹24.36 / Day +₹94.88"],
        ["7", "City with most negative night CM / order", "Hyderabad -₹54.67 (Gurugram -₹53.49, Mumbai -₹12.34, Bengaluru -₹4.69)"],
        ["8", "Night repeat rate (2+ night orders)", "85.72% (descriptive, no control group)"],
        ["9", "Refund rate (refund GMV / GMV)", "Night 2.72% / Day 1.81%"],
        ["10", "Duplicate order rows removed", "3,702"],
        ["11", "Raw rows stamped in UTC ('Z')", "102,224"],
        ["12", "Night orders / assigned user (lift)", "Free 0.7467 vs Control 0.6501 (+14.85%)"],
    ]
    story.append(_styled_table(["#", "Question", "Answer"], summary_q, [w * 0.06, w * 0.39, w * 0.55], s, pad_v=3))
    story.append(Spacer(1, 6))
    story.append(Paragraph("Exact SQL Queries (sql/questions.sql)", s["h3"]))
    for header, sql_text in _parse_sql_blocks(data["questions_sql"]):
        story.append(Paragraph(f"<b>{header}</b>", s["small"]))
        story.append(Preformatted(sql_text, s["code"]))
        story.append(Spacer(1, 3))

    # Page 3: Unit Economics
    story.append(PageBreak())
    story.append(Paragraph("5. Unit Economics (Post-Launch W9–W16)", s["h2"]))
    wf_rows = [
        [
            r["period"],
            f"{r['orders']:,}",
            _fmt_inr(r["net_revenue"]),
            _fmt_inr(r["rider_cost"]),
            _fmt_inr(r["packaging_cost"]),
            _fmt_inr(r["variable_contribution"]),
            _fmt_inr(r["store_cost"]),
            _fmt_inr(r["total_margin"]),
            _fmt_inr(r["cm_per_order"]),
        ]
        for r in econ["waterfall"]
    ]
    story.append(Paragraph("Margin Waterfall", s["h3"]))
    story.append(_styled_table(
        ["Period", "Orders", "Net Rev", "Rider", "Pkg", "Var C", "Store Cost", "Total Margin", "CM/Ord"],
        wf_rows,
        [w * 0.08, w * 0.085, w * 0.13, w * 0.12, w * 0.125, w * 0.125, w * 0.125, w * 0.13, w * 0.08],
        s,
        right_cols={1, 2, 3, 4, 5, 6, 7, 8},
        pad_v=3.2,
    ))
    story.append(Paragraph(
        "<i>Note: Contribution margin is not net profit. Refund sensitivity: literal no-refund formula gives -₹21.52 night / +₹97.17 day "
        "(same conclusion). Waived night fees: ₹393,850 (₹13.42/night order). Pre/post weekly day orders: 17,906.88 → 18,047.88.</i>",
        s["small"],
    ))

    story.append(Paragraph("All 16 Night-Enabled Stores (Ordered Best to Worst Total Margin)", s["h3"]))
    st_rows = [
        [
            r["store_id"],
            r["city"],
            f"{r['orders']:,}",
            f"{r['orders_per_store_night']:.2f}",
            _fmt_inr(r["var_c_per_order"]),
            f"{r['break_even_orders_per_store_night']:.2f}",
            _fmt_inr(r["total_margin"]),
            _fmt_inr(r["cm_per_order"]),
        ]
        for r in econ["stores"]
    ]
    story.append(_styled_table(
        ["Store", "City", "Orders", "Ord/Night", "Var C/Ord", "Break-even", "Total Margin", "CM/Ord"],
        st_rows,
        [w * 0.12, w * 0.14, w * 0.10, w * 0.12, w * 0.13, w * 0.12, w * 0.15, w * 0.12],
        s,
        right_cols={2, 3, 4, 5, 6, 7},
        pad_v=2.6,
    ))

    story.append(Paragraph("Break-Even Sensitivity (Night CM / Order, Single Lever at a Time)", s["h3"]))
    sens_rows = [
        [
            f"{int(r['change_pct']):+d}%",
            _fmt_inr(r["store_cost_cm_per_order"]),
            _fmt_inr(r["rider_cost_cm_per_order"]),
            _fmt_inr(r["night_volume_cm_per_order"]),
        ]
        for _, r in data["sens"].iterrows()
    ]
    story.append(_styled_table(
        ["Change", "Store Cost Varied", "Rider Cost Varied", "Night Volume Varied*"],
        sens_rows,
        [w * 0.18, w * 0.27, w * 0.27, w * 0.28],
        s,
        right_cols={0, 1, 2, 3},
        pad_v=3,
    ))
    story.append(Paragraph(
        "*Night volume scenarios hold per-order variable economics fixed. Of the scenarios tested, combining -20% store cost and -20% rider cost yields roughly +₹1.28/order.",
        s["small"],
    ))

    # Page 4: City Day/Night & Hourly Margin Tables
    story.append(PageBreak())
    story.append(Paragraph("5b. City Day/Night &amp; Hourly Margin Tables (Post-Launch W9–W16)", s["h2"]))
    story.append(Paragraph("City Margin (Day &amp; Night)", s["h3"]))
    city_dn_rows = [
        [
            r["city"],
            r["period"],
            f"{r['orders']:,}",
            _fmt_inr(r["variable_contribution"]),
            _fmt_inr(r["store_cost"]),
            _fmt_inr(r["total_margin"]),
            _fmt_inr(r["cm_per_order"]),
        ]
        for r in sorted(econ["by_city"], key=lambda x: (x["city"], x["is_night"]))
    ]
    story.append(_styled_table(
        ["City", "Period", "Orders", "Var Contrib", "Store Cost", "Total Margin", "CM / Order"],
        city_dn_rows,
        [w * 0.16, w * 0.10, w * 0.11, w * 0.17, w * 0.15, w * 0.17, w * 0.14],
        s,
        right_cols={2, 3, 4, 5, 6},
        pad_v=2.8,
    ))

    story.append(Paragraph("Margin by Hour (IST, Since Launch — Allocated Store Cost for Hours 0–3)", s["h3"]))
    hr_rows = [
        [
            f"{int(r['hr']):02d}:00",
            "Night" if r["is_night"] else "Day",
            f"{r['orders']:,}",
            _fmt_inr(r["net_revenue"]),
            _fmt_inr(r["rider_cost"]),
            _fmt_inr(r["packaging_cost"]),
            _fmt_inr(r["store_cost"]),
            _fmt_inr(r["cm_per_order"]),
        ]
        for r in econ["hourly"]
    ]
    story.append(_styled_table(
        ["Hour (IST)", "Band", "Orders", "Net Rev", "Rider Cost", "Packaging", "Store Cost", "CM / Order"],
        hr_rows,
        [w * 0.10, w * 0.08, w * 0.10, w * 0.16, w * 0.15, w * 0.14, w * 0.15, w * 0.12],
        s,
        right_cols={2, 3, 4, 5, 6, 7},
        pad_v=2.1,
    ))

    # Page 5: Experiment & Robustness
    story.append(PageBreak())
    story.append(Paragraph("6. Free-Delivery Experiment &amp; Robustness Checks", s["h2"]))
    story.append(Paragraph(
        f"Unit of analysis: all <b>42,000 assigned customers</b> (zeros included; 21,098 free delivery vs 20,902 control, "
        f"SRM p={exp['srm']['p_value']:.4f}). Pre-launch balance: pre-orders p={exp['pre_balance']['pre_orders']['p_value']:.4f}, "
        f"pre-GMV p={exp['pre_balance']['pre_gmv']['p_value']:.4f}, city chi-square p={rob['balance']['city']['p_value']:.4f}. "
        f"Tenure showed a small imbalance (free {rob['balance']['tenure_days']['free_mean']:.2f} vs control {rob['balance']['tenure_days']['control_mean']:.2f} days, "
        f"p={rob['balance']['tenure_days']['p_value']:.4f}), but HC2 tenure-adjusted OLS barely changed effects "
        f"(night orders +{rob['tenure_adjusted_ols_hc2']['night_orders_per_user']['coef']:.4f}, "
        f"var contrib {_fmt_inr(rob['tenure_adjusted_ols_hc2']['var_c_per_user']['coef'])}).",
        s["body"],
    ))

    holm_rows = [
        [
            h["outcome"],
            f"{h['diff']:+.4f}",
            f"[{h['ci_low']:.4f}, {h['ci_high']:.4f}]",
            f"{h['raw_p_value']:.4g}",
            f"{h['holm_p_value']:.4g}",
            "Yes" if h["significant_at_0_05"] else "No",
        ]
        for h in rob["holm_correction"]
    ]
    story.append(Paragraph("Main Outcomes (Raw &amp; Holm–Bonferroni Adjusted p-values)", s["h3"]))
    story.append(_styled_table(
        ["Outcome", "Diff", "95% CI", "Raw p", "Holm p", "Sig (α=0.05)"],
        holm_rows,
        [w * 0.22, w * 0.12, w * 0.24, w * 0.14, w * 0.14, w * 0.14],
        s,
        right_cols={1, 2, 3, 4},
        pad_v=3,
    ))

    wk_rows = [
        [
            f"Week {int(r['week'])}",
            f"{r['free_per_user']:.4f}",
            f"{r['control_per_user']:.4f}",
            f"{(0.0 if abs(r['diff']) < 0.00005 else r['diff']):+.4f}",
            f"{r['lift_pct']:+.2f}%",
            "<0.0001" if r["p_value"] < 0.0001 else f"{r['p_value']:.4f}",
        ]
        for _, r in data["weekly"].iterrows()
    ]
    story.append(Paragraph("Weekly Night-Order Lift (Post-Launch Weeks 1–8)", s["h3"]))
    story.append(_styled_table(
        ["Post-launch Week", "Free / User", "Control / User", "Diff", "Lift %", "p-value"],
        wk_rows,
        [w * 0.18, w * 0.16, w * 0.16, w * 0.16, w * 0.17, w * 0.17],
        s,
        right_cols={1, 2, 3, 4, 5},
        pad_v=2.8,
    ))
    tr = exp["trend"]
    story.append(Paragraph(
        f"Clustered trend regression (<i>night_orders ~ treatment + treatment:week_idx + C(week_num)</i>, clustered by customer_id, "
        f"336,000 obs): slope = <b>{tr['slope']:.4f}</b>/user/week (95% CI [{tr['ci_low']:.4f}, {tr['ci_high']:.4f}], p={tr['p_value']:.2e}).",
        s["small"],
    ))

    city_rows = [
        [
            c["city"],
            f"{c['n_free']:,} / {c['n_control']:,}",
            f"{c['night_orders']['diff']:+.4f} [{c['night_orders']['ci_low']:.4f}, {c['night_orders']['ci_high']:.4f}]",
            f"{_fmt_inr(c['var_c_per_user']['diff'])} [{_fmt_inr(c['var_c_per_user']['ci_low'])}, {_fmt_inr(c['var_c_per_user']['ci_high'])}]",
        ]
        for c in rob["city_effects_exploratory"]
    ]
    story.append(Paragraph("Exploratory City Breakdown &amp; Interaction Tests", s["h3"]))
    story.append(_styled_table(
        ["City (exploratory)", "n (free / ctrl)", "Night Orders Diff (95% CI)", "Var Contrib Diff (95% CI)"],
        city_rows,
        [w * 0.18, w * 0.18, w * 0.30, w * 0.34],
        s,
        right_cols={1, 2, 3},
        pad_v=2.8,
    ))
    it_nf = rob["city_interaction_tests"]["night_orders_per_user"]
    it_vc = rob["city_interaction_tests"]["var_c_per_user"]
    story.append(Paragraph(
        f"Joint treatment × city interaction (HC2): night orders chi2={it_nf['chi2_stat']:.3f}, p={it_nf['p_value']:.4f}; "
        f"var contrib chi2={it_vc['chi2_stat']:.3f}, p={it_vc['p_value']:.4f}. Neither rejects homogeneity at α=0.05.",
        s["small"],
    ))

    story.append(Paragraph("7. Recommendation &amp; Limitations", s["h2"]))
    story.append(Paragraph("• <b>Decision:</b> End the free night delivery offer (given to the test group) and do not roll it out. Run a proposed 6-week consolidated night-store trial with a pre-agreed break-even stop rule.", s["bullet"]))
    story.append(Paragraph("• <b>Untested assumptions:</b> Consolidation assumes demand moves cleanly to remaining stores and SLAs hold; neither is tested in the data.", s["bullet"]))
    story.append(Paragraph("• <b>Experiment scope:</b> 8-week post-launch window; the free-delivery incentive was never withdrawn, so long-term habit formation is untested.", s["bullet"]))
    story.append(Paragraph("• <b>Cost scope:</b> Contribution margin excludes overhead, tech, marketing, and other costs not in cost_sheet.json.", s["bullet"]))
    story.append(Paragraph("• <b>Repeat rate:</b> 85.72% night repeat is descriptive (no control group or pre-launch night baseline).", s["bullet"]))

    doc.build(story)
    return out_path


def main() -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    data = _load_data()
    memo = build_cfo_memo(data)
    report = build_full_report(data)
    print(f"Wrote {memo.relative_to(PROJECT_ROOT)} ({memo.stat().st_size:,} bytes)")
    print(f"Wrote {report.relative_to(PROJECT_ROOT)} ({report.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
