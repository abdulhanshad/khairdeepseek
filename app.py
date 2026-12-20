"""
Khair · Group Fund Dashboard
Single-file Streamlit app — Light default, Dark toggle,
Active/Inactive status dots, Elegant animations, Professional PDF
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import quote

import altair as alt
import pandas as pd
import requests
import streamlit as st
from fpdf import FPDF

# ═══════════════════════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════════════════════
SHEET_CSV_URL = (
    "https://docs.google.com/spreadsheets/d/e/"
    "2PACX-1vTf5u5UhcUQXpYeUPO67KgYdsd42TuyQ8KbHvwE19TIUyul-n-THa1gKCc0mPVlYbgZBEjdQagpgkgb/"
    "pub?output=csv"
)
BAHRAIN_GOLD_URL = "https://gulfnews.com/gold-forex/bahrain-gold-prices"
HOLDINGS = {
    "22K gold": {"karat": 22, "grams": 7.7},
    "24K biscuit": {"karat": 24, "grams": 10.0},
}
CACHE_TTL = 300
MONTH_RE = re.compile(r"^[A-Za-z]{3}-\d{2}$")
MONEY_RE = re.compile(r"^[+-]?(?:\d[\d,]*\.?\d*|\.\d+)$")

# Theme colours
NAVY_DARK = (6, 13, 31)
NAVY_SURFACE = (11, 23, 48)
NAVY_SOFT = (18, 33, 66)
CHERRY = (180, 18, 47)
CHERRY_BRIGHT = (244, 63, 94)
INK_DARK = (12, 18, 32)
MUTED = (90, 100, 128)
LIGHT_ROW = (244, 246, 251)
WHITE = (255, 255, 255)
GREEN = (5, 150, 105)
RED = (220, 38, 38)
AMBER = (217, 119, 6)

st.set_page_config(
    page_title="Khair · Group Fund",
    page_icon=":material/savings:",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ═══════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════
def cell_number(value):
    if value is None:
        return None
    value = value.strip().replace("\u00a0", "")
    if not value or value in {"-", "–", "—"}:
        return None
    negative = value.startswith("(") and value.endswith(")")
    raw = value[1:-1] if negative else value
    raw = re.sub(r"\b(?:BHD|BD)\b", "", raw, flags=re.IGNORECASE).replace(",", "").strip()
    if not MONEY_RE.match(raw):
        return None
    number = float(raw)
    return -number if negative else number


def normalize_status(val) -> str:
    if val is None:
        return "Active"
    s = str(val).strip().lower()
    if s in {"inactive", "no", "n", "0", "false", "left", "removed", "exited", "paused"}:
        return "Inactive"
    return "Active"


def parse_sheet(text):
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    header_index = next(
        (i for i, row in enumerate(rows)
         if any(c.strip().lower() == "name" for c in row)
         and sum(bool(MONTH_RE.match(c.strip())) for c in row) > 1),
        None,
    )
    if header_index is None:
        raise ValueError("The CSV does not contain a Name column and month columns.")

    header = [c.strip() for c in rows[header_index]]
    name_index = next(i for i, c in enumerate(header) if c.lower() == "name")
    month_indices = [i for i, c in enumerate(header) if MONTH_RE.match(c)]
    months = [header[i] for i in month_indices]

    reg_idx = next((i for i, c in enumerate(header) if c.lower().startswith("reg")), None)
    phone_idx = next((i for i, c in enumerate(header) if re.search(r"phone|whats.?app|mobile|contact", c, re.I)), None)
    email_idx = next((i for i, c in enumerate(header) if re.search(r"e.?mail", c, re.I)), None)
    status_idx = next(
        (i for i, c in enumerate(header) if re.search(r"status|active|membership", c, re.I)),
        None,
    )

    members = []
    next_row = header_index + 1
    for row in rows[next_row:]:
        name = row[name_index].strip() if name_index < len(row) else ""
        if not name:
            break
        payments = [cell_number(row[i] if i < len(row) else None) or 0.0 for i in month_indices]
        reg = cell_number(row[reg_idx]) if reg_idx is not None and reg_idx < len(row) else None
        phone = row[phone_idx].strip() if phone_idx is not None and phone_idx < len(row) else ""
        email = row[email_idx].strip() if email_idx is not None and email_idx < len(row) else ""
        status_raw = row[status_idx] if status_idx is not None and status_idx < len(row) else ""
        member = {
            "Name": name,
            "Registration fee": reg or 0.0,
            "Phone": phone,
            "Email": email,
            "Status": normalize_status(status_raw),
        }
        member.update({m: a for m, a in zip(months, payments)})
        members.append(member)
        next_row += 1

    if not members:
        raise ValueError("The sheet has month headers but no member rows.")

    active_members = [m for m in members if m["Status"] == "Active"] or members
    amounts = [m[month] for m in active_members for month in months if m[month] > 0]
    monthly_fee = float(pd.Series(amounts).median()) if amounts else 10.0

    ledger = {}
    gold_values = {22: None, 24: None}
    iban_no = ""
    labels = ("reg. fee", "meeting exp.", "total collection", "total outstanding",
              "gold", "kuri", "rounding", "balance")
    for row in rows[next_row:]:
        for idx, cell in enumerate(row):
            if re.fullmatch(r"iban\s*(?:no\.?|number)?\s*:?", cell.strip(), re.I):
                iban_no = next((c.strip() for c in row[idx + 1:] if c.strip()), iban_no)
            gm = re.search(r"\bgold\s*(22|24)\s*k\b", cell.strip(), re.I)
            if gm:
                v = next((p for c in row[idx + 1:] if (p := cell_number(c)) is not None), None)
                if v is not None:
                    gold_values[int(gm.group(1))] = v
        for idx, cell in enumerate(row):
            label = cell.strip().lower()
            if label in labels:
                v = next((p for c in row[idx + 1:] if (p := cell_number(c)) is not None), None)
                if v is not None:
                    ledger[label] = v
                break

    monthly = []
    for month in months:
        collected = sum(m[month] for m in members)
        active_count = sum(1 for m in members if m["Status"] == "Active")
        monthly.append({
            "Month": month,
            "Collected (BHD)": collected,
            "Paid members": sum(m[month] > 0 for m in members),
            "Expected (BHD)": active_count * monthly_fee,
        })

    return {
        "members": pd.DataFrame(members),
        "months": months,
        "monthly": pd.DataFrame(monthly),
        "ledger": ledger,
        "monthly_fee": monthly_fee,
        "gold_purchase_values": gold_values,
        "has_phone_column": phone_idx is not None,
        "has_email_column": email_idx is not None,
        "has_status_column": status_idx is not None,
        "iban_no": iban_no,
        "has_iban_value": bool(iban_no),
        "loaded_at": datetime.now().astimezone(),
    }


class _TableReader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self.rows, self.row, self.cell = [], [], [], []
        self.in_table = self.in_row = self.in_cell = False

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.in_table, self.rows = True, []
        elif self.in_table and tag == "tr":
            self.in_row, self.row = True, []
        elif self.in_table and self.in_row and tag in {"td", "th"}:
            self.in_cell, self.cell = True, []

    def handle_data(self, data):
        if (s := data.strip()) and self.in_cell:
            self.cell.append(s)

    def handle_endtag(self, tag):
        if self.in_table and self.in_cell and tag in {"td", "th"}:
            self.row.append(" ".join(self.cell).strip())
            self.in_cell = False
        elif self.in_table and self.in_row and tag == "tr":
            if self.row:
                self.rows.append(self.row)
            self.in_row = False
        elif tag == "table" and self.in_table:
            self.tables.append(self.rows)
            self.in_table = False


def gold_positions(rates, purchase_values):
    if not rates or any(purchase_values.get(k) is None for k in (22, 24)):
        return []
    out = []
    for name, holding in HOLDINGS.items():
        rate = float(rates[f"{holding['karat']}K"])
        value = rate * holding["grams"]
        sheet_val = float(purchase_values[holding["karat"]])
        if sheet_val > 150:
            cost = sheet_val
            purchase_rate = cost / holding["grams"]
        else:
            purchase_rate = sheet_val
            cost = purchase_rate * holding["grams"]
        pnl = value - cost
        out.append({
            "Holding": name, "Weight": holding["grams"], "Rate": rate,
            "Purchase rate": purchase_rate, "Cost": cost, "Value": value,
            "P/L": pnl, "P/L %": pnl / cost * 100 if cost else 0.0,
        })
    return out


def money(v, signed=False):
    return f"{v:+,.2f}" if signed else f"{v:,.2f}"


def month_label(v):
    try:
        return datetime.strptime(v, "%b-%y").strftime("%b %Y")
    except ValueError:
        return v


def normalize_phone(v):
    d = re.sub(r"\D", "", v)
    if d.startswith("00"):
        d = d[2:]
    if len(d) == 8:
        return "973" + d
    if 10 <= len(d) <= 15:
        return d
    return None


# ═══════════════════════════════════════════════════════════════
# PROFESSIONAL PDF REPORT TEMPLATE
# ═══════════════════════════════════════════════════════════════
def _clean_pdf_cell(v):
    if v is None:
        return "—"
    try:
        if pd.isna(v):
            return "—"
    except Exception:
        pass
    return str(v)


class KhairReport(FPDF):
    def __init__(self, title, subtitle):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.report_title = title
        self.report_subtitle = subtitle
        self.set_auto_page_break(auto=True, margin=18)
        self.set_margins(14, 14, 14)

    def header(self):
        self.set_fill_color(*NAVY_DARK)
        self.rect(0, 0, 210, 34, "F")
        self.set_fill_color(*CHERRY_BRIGHT)
        self.rect(0, 34, 210, 1.6, "F")

        self.set_fill_color(*CHERRY_BRIGHT)
        self.rect(14, 9, 9, 9, "F")
        self.set_text_color(*WHITE)
        self.set_font("Helvetica", "B", 11)
        self.set_xy(14, 10)
        self.cell(9, 7, "K", align="C")

        self.set_xy(26, 9)
        self.set_font("Helvetica", "B", 9)
        self.set_text_color(180, 195, 220)
        self.cell(0, 4, "KHAIR  /  GROUP FUND", ln=2)

        self.set_xy(26, 15)
        self.set_font("Helvetica", "B", 15)
        self.set_text_color(*WHITE)
        self.cell(0, 8, self.report_title, ln=2)

        self.set_xy(14, 25)
        self.set_font("Helvetica", "", 8.5)
        self.set_text_color(180, 195, 220)
        self.cell(0, 4, f"{self.report_subtitle}  ·  Generated {datetime.now():%d %b %Y, %H:%M}", ln=0)

        self.set_xy(14, 42)

    def footer(self):
        self.set_y(-14)
        self.set_font("Helvetica", "", 7.5)
        self.set_text_color(*MUTED)
        self.cell(0, 4, "Khair Group Fund · Confidential report", align="L")
        self.set_x(180)
        self.cell(0, 4, f"Page {self.page_no()}", align="R")

    def kpi_band(self, items):
        y = self.get_y()
        gap = 4
        w = (210 - 28 - gap * (len(items) - 1)) / len(items)
        for i, (label, value, accent) in enumerate(items):
            x = 14 + i * (w + gap)
            self.set_fill_color(*NAVY_SOFT)
            self.rounded_rect(x, y, w, 22, 3, 3, style="F")
            self.set_fill_color(*accent)
            self.rounded_rect(x, y, 2.2, 22, 1, 1, style="F")
            self.set_text_color(180, 195, 220)
            self.set_font("Helvetica", "B", 7)
            self.set_xy(x + 6, y + 4)
            self.cell(w - 8, 4, label.upper(), ln=0)
            self.set_text_color(*WHITE)
            self.set_font("Helvetica", "B", 14)
            self.set_xy(x + 6, y + 9)
            self.cell(w - 8, 9, str(value), ln=0)
        self.set_xy(14, y + 28)

    def section_title(self, title):
        if self.get_y() > 250:
            self.add_page()
        y = self.get_y()
        self.set_fill_color(*CHERRY_BRIGHT)
        self.rect(14, y + 1, 3, 5, "F")
        self.set_xy(19, y)
        self.set_text_color(*CHERRY)
        self.set_font("Helvetica", "B", 12)
        self.cell(0, 7, title, ln=2)
        self.set_y(y + 10)

    def table(self, headers, rows, col_widths=None, align=None):
        if self.get_y() > 250:
            self.add_page()
        y = self.get_y()
        if col_widths is None:
            col_widths = [(210 - 28) / len(headers)] * len(headers)
        total_w = sum(col_widths)
        scale = (210 - 28) / total_w
        col_widths = [w * scale for w in col_widths]
        if align is None:
            align = ["L"] + ["R"] * (len(headers) - 1)

        self.set_fill_color(*NAVY_SURFACE)
        self.set_text_color(*WHITE)
        self.set_font("Helvetica", "B", 8)
        x = 14
        for i, h in enumerate(headers):
            self.set_xy(x, y)
            self.cell(col_widths[i], 8, str(h)[:30], align=align[i], fill=True)
            x += col_widths[i]
        y += 8

        self.set_font("Helvetica", "", 8)
        for ri, row in enumerate(rows):
            if y > 265:
                self.add_page()
                y = self.get_y()
                self.set_fill_color(*NAVY_SURFACE)
                self.set_text_color(*WHITE)
                self.set_font("Helvetica", "B", 8)
                x = 14
                for i, h in enumerate(headers):
                    self.set_xy(x, y)
                    self.cell(col_widths[i], 8, str(h)[:30], align=align[i], fill=True)
                    x += col_widths[i]
                y += 8
                self.set_font("Helvetica", "", 8)

            self.set_fill_color(*(LIGHT_ROW if ri % 2 == 0 else WHITE))
            self.set_text_color(*INK_DARK)
            x = 14
            for ci, cell in enumerate(row):
                txt = _clean_pdf_cell(cell)
                self.set_text_color(*INK_DARK)
                if ci > 0 and re.match(r"^-[\d,]+\.?\d*$", txt.replace("BHD", "").replace("+", "").strip()):
                    self.set_text_color(*RED)
                elif ci > 0 and re.match(r"^\+[\d,]+\.?\d*$", txt.strip()):
                    self.set_text_color(*GREEN)
                self.set_xy(x, y)
                self.cell(col_widths[ci], 6.5, txt[:30], align=align[ci], fill=True)
                x += col_widths[ci]
            y += 6.5

        self.set_y(y + 4)


def make_pdf(title, subtitle, sections, kpis=None):
    pdf = KhairReport(title, subtitle)
    pdf.add_page()
    if kpis:
        pdf.kpi_band(kpis)
    for sec in sections:
        sec_title, headers, rows = sec
        pdf.section_title(sec_title)
        pdf.table(headers, rows)
    out = pdf.output(dest="S")
    return bytes(out) if isinstance(out, bytearray) else out.encode("latin1")


# ═══════════════════════════════════════════════════════════════
# CACHED LOADERS
# ═══════════════════════════════════════════════════════════════
@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def fetch_sheet():
    s = requests.Session()
    s.trust_env = False
    r = s.get(SHEET_CSV_URL, headers={"Cache-Control": "no-cache"}, timeout=25)
    r.raise_for_status()
    return parse_sheet(r.text)


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def fetch_gold():
    s = requests.Session()
    s.trust_env = False
    r = s.get(BAHRAIN_GOLD_URL, timeout=25)
    r.raise_for_status()
    p = _TableReader()
    p.feed(r.text)
    rates = {}
    for table in p.tables:
        for row in table:
            if not row:
                continue
            lbl = row[0].lower()
            k = 24 if "24 carat" in lbl else 22 if "22 carat" in lbl else None
            if k is None:
                continue
            avail = [v for c in row[1:4] if (v := cell_number(c)) is not None]
            if avail:
                rates[k] = avail[-1]
    if 22 not in rates or 24 not in rates:
        raise ValueError("Rates unavailable")
    return {"22K": rates[22], "24K": rates[24],
            "rate_date": datetime.now().strftime("%d %b %Y")}


# ═══════════════════════════════════════════════════════════════
# CSS — design + status dots + elegant animations
# ═══════════════════════════════════════════════════════════════
def inject_css():
    st.html("""
    <style>
    :root {
      --canvas:#F4F6FB; --surface:#FFFFFF; --surface-2:#EEF1F8; --surface-3:#E4E9F4;
      --ink:#0C1220; --muted:#5A6480; --dim:#8A94AC; --border:#DCE3EF;
      --primary:#B3122F; --primary-bright:#E11D48; --primary-soft:#FBE9EC; --primary-ink:#FFFFFF;
      --success:#059669; --success-soft:#DCFCE7;
      --danger:#DC2626; --danger-soft:#FEE2E2;
      --warn:#D97706; --warn-soft:#FEF3C7;
      --shadow-sm: 0 1px 2px rgba(15,20,25,.04);
      --shadow-md: 0 4px 14px rgba(15,20,25,.08);
      --shadow-lg: 0 16px 48px rgba(15,20,25,.12);
      --glow: 0 0 24px rgba(225,29,72,.25);
      --radius: 16px;
      --ease: cubic-bezier(.2,.8,.2,1);
      --ease-soft: cubic-bezier(.4,0,.2,1);
      --grid: rgba(15,20,25,.03);
    }
    body.khair-dark {
      --canvas:#060D1F; --surface:#0B1730; --surface-2:#122142; --surface-3:#1A2C54;
      --ink:#E4ECF7; --muted:#7B92B5; --dim:#4A5E7F; --border:#1A2B4D;
      --primary:#C4123A; --primary-bright:#F43F5E; --primary-soft:#2A0E1A; --primary-ink:#FFFFFF;
      --success:#34D399; --success-soft:#0A2E22;
      --danger:#F87171; --danger-soft:#2E1414;
      --warn:#FBBF24; --warn-soft:#2E2510;
      --shadow-sm: 0 1px 2px rgba(2,8,24,.6);
      --shadow-md: 0 4px 14px rgba(2,8,24,.6), 0 1px 2px rgba(2,8,24,.5);
      --shadow-lg: 0 16px 48px rgba(2,8,24,.8), 0 4px 10px rgba(2,8,24,.6);
      --glow: 0 0 24px rgba(244,63,94,.35);
      --grid: rgba(100,140,220,.05);
    }

    /* Smooth theme transition */
    html, body, .stApp, [data-testid="stAppViewContainer"] {
      transition: background-color .35s var(--ease), color .35s var(--ease);
    }

    html, body, .stApp, [data-testid="stAppViewContainer"],
    [data-testid="stAppViewContainer"] > .main,
    [data-testid="stHeader"], [data-testid="stToolbar"] {
      background: var(--canvas) !important; color: var(--ink) !important;
    }
    [data-testid="stHeader"], [data-testid="stToolbar"] { display: none !important; }
    [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] { display: none !important; }
    .block-container {
      padding-top: 0 !important; padding-bottom: 2rem !important;
      padding-left: 1rem !important; padding-right: 1rem !important;
      max-width: 1280px !important;
    }
    /* Tables */
    [data-testid="stDataFrame"], [data-testid="stDataFrame"] *,
    [data-testid="stDataFrameResizable"], [data-testid="stDataFrame"] canvas {
      background: var(--surface) !important; color: var(--ink) !important;
      border-color: var(--border) !important;
    }
    .stDataFrame thead tr th, .stDataFrame tbody tr td {
      background: var(--surface) !important; color: var(--ink) !important;
    }
    .stDataFrame [role="columnheader"] {
      background: var(--surface-2) !important; color: var(--muted) !important;
      border-bottom: 1px solid var(--border) !important;
    }
    /* Inputs */
    .stTextInput input, .stTextArea textarea, .stNumberInput input,
    .stSelectbox [data-baseweb="select"] > div, .stMultiSelect [data-baseweb="select"] > div,
    [data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div {
      background: var(--surface-2) !important; color: var(--ink) !important;
      border: 1px solid var(--border) !important; border-radius: 9px !important;
    }
    .stTextInput input::placeholder, .stTextArea textarea::placeholder { color: var(--muted) !important; }
    label, .stMarkdown, .stMarkdown p, .stMarkdown span,
    .stTextInput label, .stSelectbox label, .stTextArea label, .stMultiSelect label {
      color: var(--ink) !important;
    }
    .stCaption, [data-testid="stCaptionContainer"] { color: var(--muted) !important; }
    .stAlert, .stAlert > div {
      background: var(--surface-2) !important; color: var(--ink) !important;
      border: 1px solid var(--border) !important;
    }
    .stTabs [data-baseweb="tab-list"] {
      gap: 4px; background: transparent !important;
      border-bottom: 1px solid var(--border) !important;
    }
    .stTabs [data-baseweb="tab"] {
      background: var(--surface) !important; color: var(--muted) !important;
      border: 1px solid var(--border) !important; border-radius: 9px !important;
      padding: 7px 13px !important;
    }
    .stTabs [aria-selected="true"] {
      background: var(--primary-soft) !important; color: var(--primary-bright) !important;
      border-color: rgba(244,63,94,.4) !important;
    }
    [data-testid="stVerticalBlockBorderWrapper"] {
      background: var(--surface) !important; border-color: var(--border) !important;
      border-radius: 14px !important;
    }
    [data-testid="stMetric"] {
      background: var(--surface-2) !important; border-radius: 10px; padding: 10px;
    }
    [data-testid="stMetricLabel"], [data-testid="stMetricValue"] { color: var(--ink) !important; }

    /* Buttons */
    .stButton > button {
      background: var(--surface) !important; color: var(--ink) !important;
      border: 1px solid var(--border) !important; border-radius: 9px !important;
      font-weight: 500 !important; font-size: 13px !important;
      padding: 7px 13px !important;
      transition: all .25s var(--ease) !important;
    }
    .stButton > button:hover {
      border-color: var(--primary-bright) !important; color: var(--primary-bright) !important;
      transform: translateY(-1px);
      box-shadow: 0 4px 12px var(--glow);
    }
    .stButton > button[kind="primary"] {
      background: linear-gradient(135deg, var(--primary-bright), var(--primary)) !important;
      color:#fff !important; border-color: var(--primary) !important;
      box-shadow: var(--glow) !important;
      position: relative; overflow: hidden;
    }
    .stButton > button[kind="primary"]::after {
      content: ""; position: absolute; top: 0; left: -100%; width: 60%; height: 100%;
      background: linear-gradient(90deg, transparent, rgba(255,255,255,.35), transparent);
      animation: shimmer 3.2s ease-in-out infinite;
    }
    .stDownloadButton > button {
      background: var(--surface) !important; color: var(--ink) !important;
      border: 1px solid var(--border) !important; border-radius: 9px !important;
      transition: all .25s var(--ease) !important;
    }
    .stDownloadButton > button:hover {
      border-color: var(--primary-bright) !important; color: var(--primary-bright) !important;
      transform: translateY(-1px);
    }
    .stLinkButton a {
      background: var(--surface) !important; color: var(--ink) !important;
      border: 1px solid var(--border) !important; border-radius: 9px !important;
      padding: 7px 13px !important;
    }

    /* Grid background */
    [data-testid="stAppViewContainer"]::before {
      content:""; position:fixed; inset:0; z-index:0; pointer-events:none;
      background-image:
        linear-gradient(var(--grid) 1px, transparent 1px),
        linear-gradient(90deg, var(--grid) 1px, transparent 1px);
      background-size:48px 48px;
      mask-image: radial-gradient(ellipse 80% 60% at 50% 0%, #000 40%, transparent 100%);
    }
    [data-testid="stAppViewContainer"]::after {
      content:""; position:fixed; top:-300px; left:50%; transform:translateX(-50%);
      width:900px; height:700px; z-index:0; pointer-events:none;
      background:
        radial-gradient(ellipse at center, rgba(30,80,180,.35) 0%, transparent 60%),
        radial-gradient(ellipse at center, rgba(244,63,94,.15) 0%, transparent 60%);
      opacity:.55; animation:breathe 8s ease-in-out infinite;
    }
    @keyframes breathe { 0%,100% { opacity:.4; } 50% { opacity:.75; } }
    @keyframes fadeUp { from { opacity:0; transform:translateY(10px); } to { opacity:1; transform:translateY(0); } }
    @keyframes fadeIn { from { opacity:0; } to { opacity:1; } }
    @keyframes shimmer {
      0% { left: -100%; }
      60%, 100% { left: 130%; }
    }
    @keyframes pulse {
      0%,100% { box-shadow: 0 0 0 0 var(--success); }
      50% { box-shadow: 0 0 0 5px transparent; }
    }
    @keyframes pulseDot {
      0%,100% { transform: scale(1); opacity: 1; }
      50% { transform: scale(1.35); opacity: .6; }
    }
    @keyframes ringPulse {
      0% { box-shadow: 0 0 0 0 rgba(244,63,94,.5); }
      70% { box-shadow: 0 0 0 14px rgba(244,63,94,0); }
      100% { box-shadow: 0 0 0 0 rgba(244,63,94,0); }
    }
    @keyframes gradientShift {
      0%,100% { background-position: 0% 50%; }
      50% { background-position: 100% 50%; }
    }

    /* Hero / topbar */
    .khair-hero {
      display: flex; align-items: center; gap: 16px; flex-wrap: wrap;
      padding: 12px 24px; margin: 0 -1rem 20px;
      border-bottom: 1px solid var(--border);
      background: color-mix(in srgb, var(--canvas) 85%, transparent);
      backdrop-filter: blur(16px) saturate(140%);
      position: sticky; top: 0; z-index: 30;
      animation: fadeIn .4s var(--ease) both;
    }
    .khair-brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 17px; letter-spacing: -.3px; color: var(--ink); }
    .khair-brand-mark {
      display: inline-grid; place-items: center; width: 32px; height: 32px;
      border-radius: 9px; background: linear-gradient(135deg, var(--primary-bright), var(--primary));
      color:#fff; font-weight: 800; font-size: 14px; box-shadow: var(--glow);
      transition: transform .3s var(--ease);
    }
    .khair-brand:hover .khair-brand-mark { transform: rotate(-8deg) scale(1.05); }
    .khair-brand .ar { font-size: 12px; color: var(--muted); margin-left: 2px; }

    .khair-nav { display: flex; gap: 2px; margin-left: 8px; flex-wrap: wrap; }
    .khair-nav a {
      position: relative; padding: 8px 13px; border-radius: 8px; font-size: 13.5px;
      font-weight: 500; color: var(--muted); text-decoration: none; transition: color .2s;
    }
    .khair-nav a::after {
      content: ""; position: absolute; left: 13px; right: 13px; bottom: 4px; height: 2px;
      background: var(--primary-bright); border-radius: 1px;
      transform: scaleX(0); transform-origin: left;
      transition: transform .28s var(--ease);
    }
    .khair-nav a:hover { color: var(--ink); }
    .khair-nav a:hover::after { transform: scaleX(1); }
    .khair-nav a.active { color: var(--primary-bright); font-weight: 600; background: var(--primary-soft); }

    .khair-top-right { margin-left: auto; display: flex; align-items: center; gap: 8px; }
    .khair-pill {
      display: inline-flex; align-items: center; gap: 7px; padding: 6px 11px;
      border-radius: 999px; background: var(--surface); border: 1px solid var(--border);
      font-size: 12px; color: var(--muted);
      transition: border-color .25s var(--ease);
    }
    .khair-pill:hover { border-color: var(--primary-bright); }
    .khair-live-dot {
      width: 7px; height: 7px; border-radius: 50%; background: var(--success);
      animation: pulse 2s ease-in-out infinite;
    }
    .khair-btn {
      padding: 8px 14px; border-radius: 9px; border: 1px solid var(--border);
      background: var(--surface); color: var(--ink); font-family: inherit; font-size: 13px;
      font-weight: 500; cursor: pointer; display: inline-flex; align-items: center; gap: 6px;
      transition: all .25s var(--ease); text-decoration: none;
    }
    .khair-btn:hover {
      border-color: var(--primary-bright); color: var(--primary-bright);
      transform: translateY(-1px);
    }
    .khair-btn.primary {
      background: linear-gradient(135deg, var(--primary-bright), var(--primary));
      border-color: var(--primary); color: #fff; box-shadow: var(--glow);
      position: relative; overflow: hidden;
    }
    .khair-btn.primary:hover { filter: brightness(1.1); }
    .khair-btn.icon { padding: 8px; }

    .khair-eyebrow {
      font-size: 11px; font-weight: 600; letter-spacing: .14em; text-transform: uppercase;
      color: var(--primary-bright); margin-bottom: 6px;
      display: inline-flex; align-items: center; gap: 6px;
      animation: fadeUp .4s var(--ease) both;
    }
    .khair-eyebrow::before { content: ""; width: 16px; height: 1px; background: var(--primary-bright); }
    .khair-title {
      margin: 0; font-size: 26px; font-weight: 700; letter-spacing: -.6px;
      color: var(--ink); animation: fadeUp .45s var(--ease) both;
    }
    .khair-sub { margin: 6px 0 0; color: var(--muted); font-size: 13.5px; animation: fadeUp .5s var(--ease) both; }

    /* KPI row */
    .khair-kpi-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin: 22px 0 18px; }
    .khair-kpi {
      background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 18px 18px 16px; box-shadow: var(--shadow-sm); position: relative;
      transition: transform .3s var(--ease), box-shadow .3s var(--ease), border-color .3s var(--ease);
      animation: fadeUp .55s var(--ease) both;
      animation-delay: calc(var(--i, 0) * 70ms);
      color: var(--ink); overflow: hidden;
    }
    .khair-kpi::before {
      content: ""; position: absolute; inset: 0 0 auto 0; height: 1px;
      background: linear-gradient(90deg, transparent, var(--primary-bright), transparent);
      transform: scaleX(0); transform-origin: center;
      transition: transform .5s var(--ease);
    }
    .khair-kpi:hover::before { transform: scaleX(1); }
    .khair-kpi:hover {
      transform: translateY(-3px); box-shadow: var(--shadow-lg);
      border-color: color-mix(in srgb, var(--primary-bright) 35%, var(--border));
    }
    .khair-kpi .head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
    .khair-kpi .label { font-size: 11px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
    .khair-kpi .ic {
      width: 28px; height: 28px; border-radius: 8px; display: grid; place-items: center;
      font-size: 13px; background: var(--surface-2); color: var(--muted);
      transition: transform .3s var(--ease);
    }
    .khair-kpi:hover .ic { transform: scale(1.12) rotate(-6deg); }
    .khair-kpi .value {
      font-size: 28px; font-weight: 700; letter-spacing: -.7px; line-height: 1.1;
      font-variant-numeric: tabular-nums; display: flex; align-items: baseline; gap: 5px;
      color: var(--ink); transition: transform .3s var(--ease);
    }
    .khair-kpi:hover .value { transform: scale(1.02); }
    .khair-kpi .value .cur { font-size: 12px; font-weight: 600; color: var(--muted); letter-spacing: .04em; }
    .khair-kpi .hint { font-size: 12px; color: var(--muted); margin-top: 8px; }
    .khair-kpi.primary {
      background: linear-gradient(135deg, #B3122F 0%, #7A0A20 100%);
      border-color: rgba(244,63,94,.55);
      box-shadow: var(--glow), var(--shadow-md); color: #fff;
      background-size: 160% 160%;
      animation: fadeUp .55s var(--ease) both, gradientShift 6s ease-in-out infinite;
      animation-delay: calc(var(--i, 0) * 70ms), 0s;
    }
    body.khair-dark .khair-kpi.primary {
      background: radial-gradient(ellipse at top right, rgba(244,63,94,.4), transparent 65%),
                  linear-gradient(135deg, #0A1528 0%, #2A0E1A 100%);
      background-size: 160% 160%;
    }
    .khair-kpi.primary::after {
      content: ""; position: absolute; top: 0; left: -100%; width: 40%; height: 100%;
      background: linear-gradient(90deg, transparent, rgba(255,255,255,.2), transparent);
      animation: shimmer 4.5s ease-in-out infinite;
    }
    .khair-kpi.primary .label,
    .khair-kpi.primary .value,
    .khair-kpi.primary .hint,
    .khair-kpi.primary .value .cur { color: #fff !important; }
    .khair-kpi.primary .ic { background: rgba(255,255,255,.2); color: #fff !important; }
    .khair-kpi.danger .value { color: var(--danger); }
    .khair-kpi.danger .ic { background: var(--danger-soft); color: var(--danger); }
    .khair-kpi.warn .value { color: var(--warn); }
    .khair-kpi.warn .ic { background: var(--warn-soft); color: var(--warn); }

    .khair-grid-2 { display: grid; grid-template-columns: 1.6fr 1fr; gap: 16px; margin-bottom: 16px; }
    .khair-grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-bottom: 16px; }
    .khair-card {
      background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 20px; box-shadow: var(--shadow-sm);
      animation: fadeUp .55s var(--ease) both;
      color: var(--ink); position: relative;
      transition: box-shadow .3s var(--ease), border-color .3s var(--ease);
    }
    .khair-card:hover {
      box-shadow: var(--shadow-md);
      border-color: color-mix(in srgb, var(--primary-bright) 22%, var(--border));
    }
    .khair-card h3 { margin: 0 0 4px; font-size: 15px; font-weight: 650; color: var(--ink); }
    .khair-card .sub { color: var(--muted); font-size: 12.5px; margin-bottom: 16px; }

    .khair-ring-wrap { display: flex; align-items: center; gap: 22px; }
    .khair-ring {
      width: 120px; height: 120px; border-radius: 50%; flex-shrink: 0; position: relative;
      background: conic-gradient(var(--primary-bright) var(--p, 0%), var(--surface-2) 0);
      box-shadow: var(--glow);
      animation: ringPulse 2.6s var(--ease-soft) infinite;
    }
    .khair-ring::before { content:""; position: absolute; inset: 10px; border-radius: 50%; background: var(--surface); }
    .khair-ring span {
      position: absolute; inset: 0; display: grid; place-items: center;
      font-size: 24px; font-weight: 700; letter-spacing: -.5px;
      font-variant-numeric: tabular-nums; color: var(--ink);
    }
    .khair-ring-info .big { font-size: 16px; font-weight: 650; margin-bottom: 4px; color: var(--ink); }
    .khair-ring-info .small { font-size: 12.5px; color: var(--muted); margin-bottom: 10px; }
    .khair-bar { height: 8px; border-radius: 99px; background: var(--surface-2); overflow: hidden; }
    .khair-bar > div {
      height: 100%; border-radius: inherit;
      background: linear-gradient(90deg, var(--primary), var(--primary-bright), var(--primary));
      background-size: 200% 100%;
      animation: gradientShift 3s ease infinite;
      transition: width 1s var(--ease);
    }

    .khair-list { display: flex; flex-direction: column; gap: 8px; }
    .khair-list-row {
      display: grid; grid-template-columns: 30px 1fr auto auto; gap: 12px; align-items: center;
      padding: 11px 14px; border-radius: 10px; background: var(--surface-2);
      font-size: 13.5px; border: 1px solid transparent;
      transition: all .25s var(--ease); color: var(--ink);
      animation: fadeUp .45s var(--ease) both;
      animation-delay: calc(var(--i, 0) * 55ms);
    }
    .khair-list-row:hover {
      background: color-mix(in srgb, var(--primary-bright) 12%, var(--surface-2));
      border-color: color-mix(in srgb, var(--primary-bright) 30%, transparent);
      transform: translateX(4px);
      box-shadow: 0 4px 12px var(--glow);
    }
    .khair-rank {
      width: 24px; height: 24px; border-radius: 7px; background: var(--surface);
      display: grid; place-items: center; font-size: 11.5px; font-weight: 700; color: var(--muted);
    }
    .khair-list-row.top .khair-rank { background: rgba(244,63,94,.2); color: var(--primary-bright); }
    .khair-list-row .name { font-weight: 600; color: var(--ink); display: flex; align-items: center; gap: 8px; }
    .khair-list-row .months { font-size: 11.5px; color: var(--muted); margin-top: 1px; }
    .khair-badge { font-size: 11px; font-weight: 700; padding: 3px 9px; border-radius: 999px; }
    .khair-badge.danger { background: var(--danger-soft); color: var(--danger); }
    .khair-badge.warn { background: var(--warn-soft); color: var(--warn); }
    .khair-amount { font-weight: 700; font-variant-numeric: tabular-nums; color: var(--ink); }

    /* ═══ STATUS DOTS ═══ */
    .khair-dot {
      display: inline-block; width: 9px; height: 9px; border-radius: 50%;
      flex-shrink: 0; position: relative;
    }
    .khair-dot.active {
      background: #22C55E;
      box-shadow: 0 0 0 0 rgba(34,197,94,.55), 0 0 8px rgba(34,197,94,.6);
      animation: pulse 2.2s var(--ease-soft) infinite;
    }
    .khair-dot.inactive {
      background: #EF4444;
      box-shadow: 0 0 6px rgba(239,68,68,.5);
    }
    .khair-dot.active::after {
      content: ""; position: absolute; inset: -3px; border-radius: 50%;
      border: 1.5px solid rgba(34,197,94,.5);
      animation: pulseDot 2.2s var(--ease-soft) infinite;
    }
    .khair-status-chip {
      display: inline-flex; align-items: center; gap: 6px;
      font-size: 11px; font-weight: 600;
      padding: 3px 9px; border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface-2);
    }
    .khair-status-chip.active { color: #16A34A; border-color: rgba(34,197,94,.3); }
    .khair-status-chip.inactive { color: #DC2626; border-color: rgba(239,68,68,.3); }

    .khair-gold-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 14px; }
    .khair-gold-item {
      background: var(--surface-2); border-radius: 10px; padding: 13px;
      border: 1px solid transparent; transition: all .25s var(--ease);
      animation: fadeUp .5s var(--ease) both;
    }
    .khair-gold-item:hover {
      transform: translateY(-2px) scale(1.01);
      border-color: rgba(244,63,94,.25);
      box-shadow: 0 4px 12px var(--glow);
    }
    .khair-gold-item .g-label { font-size: 11px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
    .khair-gold-item .g-value { font-size: 18px; font-weight: 700; margin-top: 5px; color: var(--ink); }
    .khair-gold-item .g-sub { font-size: 11.5px; color: var(--muted); margin-top: 2px; }
    .khair-gold-total {
      display: flex; align-items: baseline; justify-content: space-between;
      padding-top: 12px; border-top: 1px solid var(--border);
    }
    .khair-gold-total .label { font-size: 11.5px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
    .khair-gold-total .value { font-size: 18px; font-weight: 700; color: var(--ink); }
    .khair-gold-total .delta { font-size: 12.5px; font-weight: 700; color: var(--success); margin-right: 10px; }

    .khair-month-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; margin-top: 10px; }
    .khair-month-cell {
      padding: 8px 6px; border-radius: 8px; text-align: center;
      background: var(--surface-2); border: 1px solid var(--border);
      font-size: 11px; font-weight: 600; color: var(--ink);
      transition: transform .2s var(--ease);
    }
    .khair-month-cell:hover { transform: scale(1.04); }
    .khair-month-cell .m-name { color: var(--muted); font-size: 10px; text-transform: uppercase; }
    .khair-month-cell.paid { background: var(--success-soft); border-color: rgba(52,211,153,.3); color: var(--success); }
    .khair-month-cell.pending { background: var(--danger-soft); border-color: rgba(248,113,113,.3); color: var(--danger); }

    /* Report tiles */
    .khair-report-tile {
      background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 20px; box-shadow: var(--shadow-sm); display: flex; flex-direction: column; gap: 10px;
      transition: all .3s var(--ease); color: var(--ink); position: relative; overflow: hidden;
      animation: fadeUp .5s var(--ease) both;
      animation-delay: calc(var(--i, 0) * 60ms);
    }
    .khair-report-tile::before {
      content: ""; position: absolute; inset: 0 0 auto 0; height: 2px;
      background: linear-gradient(90deg, var(--primary-bright), var(--primary));
      transform: scaleX(0); transform-origin: left;
      transition: transform .4s var(--ease);
    }
    .khair-report-tile:hover { transform: translateY(-3px); box-shadow: var(--shadow-lg); border-color: color-mix(in srgb, var(--primary-bright) 35%, var(--border)); }
    .khair-report-tile:hover::before { transform: scaleX(1); }
    .khair-report-tile .icon { font-size: 24px; transition: transform .3s var(--ease); }
    .khair-report-tile:hover .icon { transform: scale(1.15) rotate(-6deg); }
    .khair-report-tile .t-title { font-size: 15px; font-weight: 650; color: var(--ink); }
    .khair-report-tile .t-desc { font-size: 12.5px; color: var(--muted); flex: 1; }

    /* Skeleton loader */
    .khair-skeleton {
      background: linear-gradient(90deg, var(--surface-2) 0%, var(--surface-3) 50%, var(--surface-2) 100%);
      background-size: 200% 100%;
      animation: shimmerBg 1.4s ease-in-out infinite;
      border-radius: 10px;
    }
    @keyframes shimmerBg {
      0% { background-position: 200% 0; }
      100% { background-position: -200% 0; }
    }

    /* Responsive */
    @media (max-width: 960px) {
      .khair-kpi-row { grid-template-columns: repeat(2, 1fr); }
      .khair-grid-2, .khair-grid-3 { grid-template-columns: 1fr; }
      .khair-hero { padding: 10px 16px; }
    }
    @media (max-width: 520px) {
      .khair-kpi-row { grid-template-columns: 1fr; }
      .khair-gold-grid { grid-template-columns: 1fr; }
      .khair-month-grid { grid-template-columns: repeat(3, 1fr); }
      .khair-top-right .khair-pill { display: none; }
      .khair-hero { gap: 8px; }
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        animation-duration: .01ms !important;
        animation-iteration-count: 1 !important;
        transition-duration: .01ms !important;
      }
    }
    </style>
    """)


# ═══════════════════════════════════════════════════════════════
# SESSION STATE
# ═══════════════════════════════════════════════════════════════
if "page" not in st.session_state:
    st.session_state.page = "dashboard"
if "theme" not in st.session_state:
    st.session_state.theme = "light"
if "status_overrides" not in st.session_state:
    st.session_state.status_overrides = {}

qp = st.query_params
if "page" in qp and qp["page"] in {"dashboard", "members", "ledger", "gold", "reminders", "reports"}:
    st.session_state.page = qp["page"]

if "toggle_theme" in qp:
    st.session_state.theme = "dark" if st.session_state.theme == "light" else "light"
    st.query_params.clear()
    st.query_params["page"] = st.session_state.page
    st.rerun()

inject_css()
if st.session_state.theme == "dark":
    st.html('<script>document.body.classList.add("khair-dark");</script>')

# Load data
if "sheet_data" not in st.session_state:
    try:
        st.session_state.sheet_data = fetch_sheet()
        st.session_state.sheet_error = None
    except Exception as e:
        st.session_state.sheet_data = None
        st.session_state.sheet_error = str(e)

if "gold_data" not in st.session_state:
    try:
        st.session_state.gold_data = fetch_gold()
    except Exception:
        st.session_state.gold_data = None

data = st.session_state.get("sheet_data")
err = st.session_state.get("sheet_error")
gold = st.session_state.get("gold_data")

# Apply overrides
if data and st.session_state.status_overrides:
    for name, status in st.session_state.status_overrides.items():
        data["members"].loc[data["members"]["Name"] == name, "Status"] = status

# ═══════════════════════════════════════════════════════════════
# TOPBAR
# ═══════════════════════════════════════════════════════════════
def render_topbar():
    pages = [
        ("dashboard", "Dashboard"), ("members", "Members"), ("ledger", "Ledger"),
        ("gold", "Gold"), ("reminders", "Reminders"), ("reports", "Reports"),
    ]
    current = st.session_state.page
    nav_html = "".join(
        f'<a href="?page={slug}" class="{"active" if slug == current else ""}">{label}</a>'
        for slug, label in pages
    )
    theme_icon = "☀" if st.session_state.theme == "dark" else "◐"
    live_month = month_label(data["months"][-1]) if data else "Loading"
    st.html(f"""
    <div class="khair-hero">
      <div class="khair-brand">
        <span class="khair-brand-mark">خ</span>
        <span>Khair</span>
        <span class="ar">خير</span>
      </div>
      <div class="khair-nav">{nav_html}</div>
      <div class="khair-top-right">
        <span class="khair-pill"><span class="khair-live-dot"></span> Live · {live_month}</span>
        <a class="khair-btn icon" href="?page={current}&toggle_theme=1" title="Toggle theme">{theme_icon}</a>
        <a class="khair-btn" href="?page={current}" onclick="window.location.reload();return false;">↻ Refresh</a>
        <a class="khair-btn primary" href="?page=reminders">↗ Share</a>
      </div>
    </div>
    """)

render_topbar()

# ═══════════════════════════════════════════════════════════════
# COMPUTED VALUES
# ═══════════════════════════════════════════════════════════════
if data is None:
    st.error(f"Couldn't load the Google Sheet. {err or ''}")
    st.stop()

members = data["members"]
months = data["months"]
fee = data["monthly_fee"]
selected_month = months[-1]
month_pos = months.index(selected_month)
months_to_date = months[: month_pos + 1]

active_members = members[members["Status"] == "Active"]
active_total = len(active_members)
paid = int((active_members[selected_month] > 0).sum())
total = len(members)
due_count = active_total - paid
due_amount = due_count * fee
total_collected = float(members[months].sum().sum())
month_collected = float(members[selected_month].sum())
completion = paid / active_total if active_total else 0

unpaid_counts = members[months_to_date].le(0).sum(axis=1)

positions = gold_positions(gold, data["gold_purchase_values"]) if gold else []
gold_pnl = sum(p["P/L"] for p in positions)
gold_cost = sum(p["Cost"] for p in positions)
gold_pct = gold_pnl / gold_cost * 100 if gold_cost else 0

pending = []
for idx, row in members.iterrows():
    if row["Status"] != "Active":
        continue
    um = [m for m in months_to_date if float(row[m]) <= 0]
    if um:
        pending.append({
            "Name": row["Name"], "Unpaid months": len(um),
            "Months": um, "Amount due": len(um) * fee,
            "Status": row["Status"],
        })
pending.sort(key=lambda d: (-d["Unpaid months"], d["Name"].lower()))

page = st.session_state.page

# ═══════════════════════════════════════════════════════════════
# DASHBOARD
# ═══════════════════════════════════════════════════════════════
if page == "dashboard":
    st.html(f"""
    <div class="khair-eyebrow">Group Fund · {month_label(selected_month)}</div>
    <h1 class="khair-title">Dashboard</h1>
    <p class="khair-sub">Connected to Google Sheets · refreshed {data['loaded_at']:%d %b %Y at %H:%M}</p>
    """)

    inactive_count = total - active_total
    st.html(f"""
    <section class="khair-kpi-row">
      <div class="khair-kpi primary" style="--i:0">
        <div class="head"><div class="label">Total collected</div><div class="ic">✦</div></div>
        <div class="value"><span class="cur">BHD</span><span>{total_collected:,.2f}</span></div>
        <div class="hint">{active_total} active · {inactive_count} inactive</div>
      </div>
      <div class="khair-kpi" style="--i:1">
        <div class="head"><div class="label">This month</div><div class="ic">◷</div></div>
        <div class="value"><span class="cur">BHD</span><span>{month_collected:,.2f}</span></div>
        <div class="hint">{paid} of {active_total} active paid</div>
      </div>
      <div class="khair-kpi danger" style="--i:2">
        <div class="head"><div class="label">Outstanding</div><div class="ic">!</div></div>
        <div class="value"><span class="cur">BHD</span><span>{due_amount:,.2f}</span></div>
        <div class="hint">{due_count} active members pending</div>
      </div>
      <div class="khair-kpi warn" style="--i:3">
        <div class="head"><div class="label">Gold P/L</div><div class="ic">◆</div></div>
        <div class="value"><span class="cur">{"+BHD" if gold_pnl >= 0 else "-BHD"}</span><span>{abs(gold_pnl):,.2f}</span></div>
        <div class="hint">{gold_pct:+.1f}% vs cost</div>
      </div>
    </section>
    """)

    st.html('<div class="khair-grid-2">')
    with st.container():
        st.html('<div class="khair-card"><h3>Collection trend</h3><div class="sub">Monthly contributions vs target</div></div>')
        chart_df = data["monthly"].melt(
            id_vars=["Month"],
            value_vars=["Collected (BHD)", "Expected (BHD)"],
            var_name="Series", value_name="BHD",
        )
        axis_color = "#7B92B5" if st.session_state.theme == "dark" else "#5A6480"
        grid_color = "rgba(100,140,220,.08)" if st.session_state.theme == "dark" else "rgba(15,20,25,.06)"
        chart = (
            alt.Chart(chart_df)
            .mark_line(point=alt.OverlayMarkDef(size=55, filled=True), strokeWidth=2.5)
            .encode(
                x=alt.X("Month:N", title=None, sort=months, axis=alt.Axis(labelAngle=0)),
                y=alt.Y("BHD:Q", title="BHD", scale=alt.Scale(zero=True)),
                color=alt.Color(
                    "Series:N",
                    scale=alt.Scale(domain=["Collected (BHD)", "Expected (BHD)"],
                                    range=["#F43F5E", "#FBBF24"]),
                    legend=alt.Legend(orient="top", title=None),
                ),
                tooltip=["Month:N", "Series:N", alt.Tooltip("BHD:Q", format=",.2f")],
            )
            .properties(height=200)
            .configure_view(stroke=None)
            .configure_axis(gridColor=grid_color, labelColor=axis_color,
                            titleColor=axis_color, domainColor=grid_color, tickColor=grid_color)
        )
        st.altair_chart(chart, width="stretch")
    with st.container():
        pct = round(completion * 100)
        st.html(f"""
        <div class="khair-card">
          <h3>Monthly progress</h3>
          <div class="sub">{month_label(selected_month)}</div>
          <div class="khair-ring-wrap">
            <div class="khair-ring" style="--p:{pct}%"><span>{pct}%</span></div>
            <div class="khair-ring-info">
              <div class="big">{paid} of {active_total} active paid</div>
              <div class="small">{due_count} pending · BHD {due_amount:,.0f}</div>
              <div class="khair-bar"><div style="width:{pct}%"></div></div>
            </div>
          </div>
        </div>
        """)
    st.html('</div>')

    st.html('<div class="khair-grid-2">')
    with st.container():
        rows_html = ""
        for i, d in enumerate(pending[:8]):
            month_str = " · ".join(m.split("-")[0] for m in d["Months"])
            badge_cls = "danger" if d["Unpaid months"] >= 3 else "warn"
            rows_html += f"""
            <div class="khair-list-row {'top' if i < 2 else ''}" style="--i:{i}">
              <div class="khair-rank">{i + 1}</div>
              <div>
                <div class="name"><span class="khair-dot active"></span>{d['Name']}</div>
                <div class="months">{month_str}</div>
              </div>
              <span class="khair-badge {badge_cls}">{d['Unpaid months']} months</span>
              <span class="khair-amount">BHD {d['Amount due']:.0f}</span>
            </div>
            """
        if not pending:
            rows_html = '<div class="khair-sub">Everyone is paid through the selected month. 🎉</div>'
        st.html(f"""
        <div class="khair-card">
          <h3>Most pending members</h3>
          <div class="sub">Active members · through {month_label(selected_month)}</div>
          <div class="khair-list">{rows_html}</div>
        </div>
        """)
    with st.container():
        gold_html = ""
        if positions:
            items = "".join(
                f'<div class="khair-gold-item"><div class="g-label">{p["Holding"]} · {p["Weight"]:g}g</div>'
                f'<div class="g-value">BHD {p["Value"]:,.2f}</div>'
                f'<div class="g-sub">BHD {p["Rate"]:.2f}/g</div></div>'
                for p in positions
            )
            gold_html = f"""
            <div class="khair-gold-grid">{items}</div>
            <div class="khair-gold-total">
              <span class="label">Total value</span>
              <div>
                <span class="delta">{"+BHD" if gold_pnl >= 0 else "-BHD"} {abs(gold_pnl):,.2f}</span>
                <span class="value">BHD {sum(p["Value"] for p in positions):,.2f}</span>
              </div>
            </div>
            """
        else:
            gold_html = '<div class="khair-sub">Add Gold 22k / Gold 24k values to the sheet.</div>'
        st.html(f"""
        <div class="khair-card">
          <h3>Gold portfolio</h3>
          <div class="sub">Live Bahrain rates · estimated</div>
          {gold_html}
        </div>
        """)
    st.html('</div>')

# ═══════════════════════════════════════════════════════════════
# MEMBERS — with status dots + Active/Inactive filter + toggle
# ═══════════════════════════════════════════════════════════════
elif page == "members":
    st.html(f"""
    <div class="khair-eyebrow">Members · {month_label(selected_month)}</div>
    <h1 class="khair-title">Members</h1>
    <p class="khair-sub">Search, filter status, inspect payment history.</p>
    """)

    c1, c2, c3, c4 = st.columns([1.2, 1, 1, 1])
    with c1:
        search = st.text_input("Search by name", key="mem_search", placeholder="e.g. Ahmed")
    with c2:
        sel_month = st.selectbox("Month", months, index=len(months) - 1,
                                 format_func=month_label, key="mem_month")
    with c3:
        status_filter = st.segmented_control(
            "Member status", ["Everyone", "Active", "Inactive"],
            default="Everyone", key="mem_status_filter",
        )
    with c4:
        payment_filter = st.segmented_control(
            "Payment", ["Everyone", "Pending", "Paid"],
            default="Everyone", key="mem_payment_filter",
        )

    mtd = months[: months.index(sel_month) + 1]
    uc = members[mtd].le(0).sum(axis=1)
    view = members[["Name", "Status", "Registration fee"]].copy()
    view["Paid"] = members[mtd].gt(0).sum(axis=1)
    view["Unpaid"] = uc.values
    view["Contributed"] = members[months].sum(axis=1)
    view["This month"] = members[sel_month].map(lambda a: "Paid" if a > 0 else "Pending")
    view["Outstanding"] = uc.values * fee

    if search.strip():
        view = view[view["Name"].str.contains(search.strip(), case=False, na=False)]
    if status_filter == "Active":
        view = view[view["Status"] == "Active"]
    elif status_filter == "Inactive":
        view = view[view["Status"] == "Inactive"]
    if payment_filter == "Pending":
        view = view[view["This month"] == "Pending"]
    elif payment_filter == "Paid":
        view = view[view["This month"] == "Paid"]

    view = view.sort_values(["Status", "Unpaid"], ascending=[True, False])

    # Build custom HTML table with status dot inline
    rows_html = ""
    for i, (_, r) in enumerate(view.iterrows()):
        is_active = r["Status"] == "Active"
        dot_cls = "active" if is_active else "inactive"
        status_label = r["Status"]
        this_cls = "paid" if r["This month"] == "Paid" else "pending"
        rows_html += f"""
        <div class="khair-list-row" style="--i:{i};grid-template-columns:1fr auto auto auto auto auto;">
          <div class="name"><span class="khair-dot {dot_cls}"></span>{r['Name']}</div>
          <span class="khair-status-chip {dot_cls.lower()}">
            <span class="khair-dot {dot_cls}"></span>{status_label}
          </span>
          <span class="khair-amount">BHD {r['Contributed']:,.0f}</span>
          <span class="khair-badge {'warn' if r['Unpaid'] > 0 else ''}" style="{'background:var(--success-soft);color:var(--success)' if r['Unpaid'] == 0 else ''}">{int(r['Unpaid'])} pending</span>
          <span class="khair-badge {this_cls}">{r['This month']}</span>
          <span class="khair-amount" style="color:var(--danger)">BHD {r['Outstanding']:,.0f}</span>
        </div>
        """
    st.html(f'<div class="khair-card" style="padding:14px"><div class="khair-list">{rows_html or "<div class=khair-sub>No members match the filters.</div>"}</div></div>')

    # Download CSV
    st.download_button(
        "📥 Download members CSV",
        data=view.to_csv(index=False).encode("utf-8-sig"),
        file_name=f"khair-members-{sel_month.lower()}.csv",
        mime="text/csv",
    )

    # Member detail + status toggle
    if len(view) > 0:
        st.markdown("### Member detail")
        pick = st.selectbox("Choose a member", view["Name"].tolist(), key="mem_pick")
        row = members.loc[members["Name"] == pick].iloc[0]
        paid_n = int(sum(row[mm] > 0 for mm in mtd))
        unpaid_n = len(mtd) - paid_n
        is_active = row["Status"] == "Active"
        dot_cls = "active" if is_active else "inactive"

        st.html(f"""
        <div class="khair-card" style="margin-bottom:12px">
          <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">
            <span class="khair-dot {dot_cls}"></span>
            <span style="font-size:20px;font-weight:700">{pick}</span>
            <span class="khair-status-chip {dot_cls}">
              <span class="khair-dot {dot_cls}"></span>{row['Status']}
            </span>
          </div>
        </div>
        """)
        cc = st.columns(4)
        cc[0].metric("Paid months", paid_n)
        cc[1].metric("Unpaid months", unpaid_n)
        cc[2].metric("Total paid", f"BHD {float(members.loc[members['Name']==pick, months].sum().sum()):,.2f}")
        cc[3].metric("Outstanding", f"BHD {unpaid_n * fee:,.2f}")

        # Status toggle
        tcol1, tcol2 = st.columns([1, 3])
        with tcol1:
            new_status = st.selectbox(
                "Change status",
                ["Active", "Inactive"],
                index=0 if is_active else 1,
                key=f"status_change_{pick}",
            )
        with tcol2:
            st.caption("")
            if st.button("💾 Apply status change", key=f"apply_status_{pick}"):
                st.session_state.status_overrides[pick] = new_status
                st.toast(f"{pick} set to {new_status}", icon="✅")
                st.rerun()

        cells = "".join(
            f'<div class="khair-month-cell {"paid" if row[mm] > 0 else "pending"}">'
            f'<div class="m-name">{month_label(mm)}</div>'
            f'<div>{"✓ Paid" if row[mm] > 0 else "✕"}</div></div>'
            for mm in months
        )
        st.html(f'<div class="khair-month-grid">{cells}</div>')

# ═══════════════════════════════════════════════════════════════
# LEDGER
# ═══════════════════════════════════════════════════════════════
elif page == "ledger":
    st.html(f"""
    <div class="khair-eyebrow">Ledger · {month_label(selected_month)}</div>
    <h1 class="khair-title">Fund ledger</h1>
    <p class="khair-sub">Values read from the ledger rows in the source sheet.</p>
    """)
    ledger = data["ledger"]

    st.html(f"""
    <section class="khair-kpi-row">
      <div class="khair-kpi primary" style="--i:0">
        <div class="head"><div class="label">Balance</div><div class="ic">◇</div></div>
        <div class="value"><span class="cur">BHD</span><span>{ledger.get("balance", 0) or 0:,.2f}</span></div>
        <div class="hint">From the ledger</div>
      </div>
      <div class="khair-kpi" style="--i:1">
        <div class="head"><div class="label">Total collection</div><div class="ic">✦</div></div>
        <div class="value"><span class="cur">BHD</span><span>{ledger.get("total collection", 0) or 0:,.2f}</span></div>
        <div class="hint">All months</div>
      </div>
      <div class="khair-kpi danger" style="--i:2">
        <div class="head"><div class="label">Total outstanding</div><div class="ic">!</div></div>
        <div class="value"><span class="cur">BHD</span><span>{ledger.get("total outstanding", 0) or 0:,.2f}</span></div>
        <div class="hint">Pending</div>
      </div>
      <div class="khair-kpi warn" style="--i:3">
        <div class="head"><div class="label">Gold</div><div class="ic">◆</div></div>
        <div class="value"><span class="cur">BHD</span><span>{ledger.get("gold", 0) or 0:,.2f}</span></div>
        <div class="hint">From the ledger</div>
      </div>
    </section>
    """)

    st.html("### Ledger breakdown")
    items = [
        ("Balance", "balance", "◇"), ("Total collection", "total collection", "✦"),
        ("Total outstanding", "total outstanding", "!"), ("Registration fees", "reg. fee", "◈"),
        ("Meeting expenses", "meeting exp.", "◷"), ("Gold", "gold", "◆"),
        ("Kuri", "kuri", "◉"), ("Rounding", "rounding", "≈"),
    ]
    tiles = ""
    for i, (label, key, icon) in enumerate(items):
        v = ledger.get(key)
        val_str = f"{v:,.2f}" if v is not None else "—"
        tiles += f"""
        <div class="khair-kpi" style="--i:{i}">
          <div class="head"><div class="label">{label}</div><div class="ic">{icon}</div></div>
          <div class="value"><span class="cur">BHD</span><span>{val_str}</span></div>
          <div class="hint">From the ledger</div>
        </div>
        """
    st.html(f'<section class="khair-kpi-row">{tiles}</section>')

    st.markdown("### Monthly totals")
    mv = data["monthly"].copy()
    mv["Month"] = mv["Month"].map(month_label)
    st.dataframe(mv, hide_index=True, use_container_width=True)

# ═══════════════════════════════════════════════════════════════
# GOLD
# ═══════════════════════════════════════════════════════════════
elif page == "gold":
    st.html(f"""
    <div class="khair-eyebrow">Gold portfolio</div>
    <h1 class="khair-title">Gold</h1>
    <p class="khair-sub">Live Bahrain rates · {gold["rate_date"] if gold else "unavailable"}</p>
    """)
    if not gold:
        st.warning("Gold rates unavailable. Try Refresh.")
    elif not positions:
        st.info("Add numeric purchase values next to Gold 22k and Gold 24k in the sheet.")
    else:
        total_val = sum(p["Value"] for p in positions)
        total_pnl = sum(p["P/L"] for p in positions)
        total_pct = total_pnl / gold_cost * 100 if gold_cost else 0
        st.html(f"""
        <section class="khair-kpi-row" style="grid-template-columns: repeat(3, 1fr);">
          <div class="khair-kpi primary" style="--i:0">
            <div class="head"><div class="label">Combined gold value</div><div class="ic">◉</div></div>
            <div class="value"><span class="cur">BHD</span><span>{total_val:,.2f}</span></div>
            <div class="hint">Current rate</div>
          </div>
          <div class="khair-kpi warn" style="--i:1">
            <div class="head"><div class="label">Combined P/L</div><div class="ic">◆</div></div>
            <div class="value"><span class="cur">{"+BHD" if total_pnl >= 0 else "-BHD"}</span><span>{abs(total_pnl):,.2f}</span></div>
            <div class="hint">{total_pct:+.2f}% vs cost</div>
          </div>
          <div class="khair-kpi warn" style="--i:2">
            <div class="head"><div class="label">P/L per member</div><div class="ic">◇</div></div>
            <div class="value"><span class="cur">{"+BHD" if total_pnl >= 0 else "-BHD"}</span><span>{abs(total_pnl / active_total):,.2f}</span></div>
            <div class="hint">Equal share across {active_total} active</div>
          </div>
        </section>
        """)
        for p in positions:
            st.html(f"""
            <div class="khair-card" style="margin-bottom:12px">
              <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:12px">
                <div><strong>{p['Holding']}</strong> · {p['Weight']:g} g</div>
                <div>Live: <strong>BHD {p['Rate']:.2f}/g</strong></div>
                <div>Purchase: <strong>BHD {p['Purchase rate']:.2f}/g</strong></div>
                <div>Value: <strong>BHD {p['Value']:,.2f}</strong></div>
                <div>P/L: <strong style="color:var(--success)">{p['P/L']:+,.2f}</strong></div>
              </div>
            </div>
            """)

# ═══════════════════════════════════════════════════════════════
# REMINDERS
# ═══════════════════════════════════════════════════════════════
elif page == "reminders":
    st.html(f"""
    <div class="khair-eyebrow">Reminders · {month_label(selected_month)}</div>
    <h1 class="khair-title">Reminders</h1>
    <p class="khair-sub">Send group updates and personal reminders.</p>
    """)
    iban = data.get("iban_no", "")
    tab_group, tab_personal, tab_email = st.tabs(["Group update", "Personal reminder", "Email reminder"])

    with tab_group:
        lines = [
            f"🌿 *KHAIR GROUP FUND | {month_label(selected_month)}*",
            "Hi, Good Day!",
            "",
            "📊 *FUND SUMMARY*",
            f"💰 Total contributions: BHD {total_collected:,.2f}",
            f"📅 This month collected: BHD {month_collected:,.2f} ({paid}/{active_total} active)",
            f"⏳ Current month outstanding: {due_count} members, BHD {due_amount:,.2f}",
            f"💳 *IBAN No: {iban or 'Not listed'}*",
        ]
        if pending:
            lines.append("\n⏳ *PENDING THROUGH THIS MONTH*\n👥 " +
                         ", ".join(f"{d['Name']} ({d['Unpaid months']} mo)" for d in pending[:20]))
        lines += ["", "Thanks and Regards,", "Khair Group Fund"]
        msg = st.text_area("Message preview", value="\n".join(lines), height=260, key="group_msg")
        st.link_button("Open WhatsApp draft", f"https://wa.me/?text={quote(msg)}", type="primary")

    with tab_personal:
        if not pending:
            st.success(f"Everyone is paid through {month_label(selected_month)}.")
        else:
            pick = st.selectbox("Pending member", [d["Name"] for d in pending], key="rem_pick")
            row = members.loc[members["Name"] == pick].iloc[0]
            um = [m for m in months_to_date if float(row[m]) <= 0]
            due = len(um) * fee
            default_msg = (
                f"🌿 *Khair Group Fund | Contribution Reminder*\n\n"
                f"Hi, Good Day! {pick},\n\n"
                "A friendly reminder that our record shows the following contribution(s) pending:\n"
                f"📅 Months pending: {', '.join(month_label(m) for m in um)}\n"
                f"🧾 Number of months: {len(um)}\n"
                f"💰 Amount due: BHD {due:,.2f}\n\n"
                f"💳 *IBAN No: {iban or 'Not listed'}*\n\n"
                "If you have already paid, please disregard this message.\n\n"
                "Thanks and Regards,\nKhair Group Fund"
            )
            phone = st.text_input("WhatsApp number",
                                  placeholder="Bahrain 8-digit or full country code",
                                  value=str(row.get("Phone", "") or ""),
                                  key=f"rem_phone_{pick}")
            msg2 = st.text_area("Reminder message", value=default_msg, height=180, key=f"rem_msg_{pick}")
            norm = normalize_phone(phone)
            if norm:
                st.link_button(f"Open WhatsApp reminder for {pick}",
                               f"https://wa.me/{norm}?text={quote(msg2)}",
                               type="primary")
            else:
                st.caption("Enter a valid number — 8-digit Bahrain numbers get +973 automatically.")

    with tab_email:
        st.caption("Prepare a BCC email for pending members.")
        if not data["has_email_column"]:
            st.info("Add an Email column to the sheet to enable recipient selection.")
        elif not pending:
            st.success(f"Everyone is paid through {month_label(selected_month)}.")
        else:
            opts = {}
            for d in pending:
                row = members.loc[members["Name"] == d["Name"]].iloc[0]
                em = str(row.get("Email", "") or "").strip()
                if "@" in em:
                    opts[f"{d['Name']} · {em}"] = em
            if not opts:
                st.info("No pending members have a valid email address.")
            else:
                picks = st.multiselect("Recipients", list(opts), default=list(opts), key="email_picks")
                subject = st.text_input("Subject",
                                        value=f"Khair contribution reminder · {month_label(selected_month)}")
                body = st.text_area("Body", height=180,
                                    value=f"🌿 Khair Group Fund | {month_label(selected_month)}\n\n"
                                          f"Friendly reminder: our records show pending contributions.\n\n"
                                          f"💳 IBAN: {iban or 'Not listed'}\n\n"
                                          f"Thanks and Regards,\nKhair Group Fund")
                if picks:
                    recipients = [opts[p] for p in picks]
                    mailto = (f"mailto:?bcc={quote(','.join(recipients))}"
                              f"&subject={quote(subject)}&body={quote(body)}")
                    st.link_button(f"Send email · {len(picks)} member(s)", mailto, type="primary")

# ═══════════════════════════════════════════════════════════════
# REPORTS
# ═══════════════════════════════════════════════════════════════
elif page == "reports":
    st.html(f"""
    <div class="khair-eyebrow">Reports</div>
    <h1 class="khair-title">Reports</h1>
    <p class="khair-sub">Filter and export professional PDFs.</p>
    """)

    f1, f2, f3, f4 = st.columns([1, 1, 1, 1.3])
    with f1:
        report_month = st.selectbox("Month", months, index=len(months) - 1,
                                    format_func=month_label, key="rep_month")
    with f2:
        report_status = st.selectbox("Status filter",
                                     ["All members", "Paid this month", "Pending this month", "Has any pending"],
                                     key="rep_status")
    with f3:
        report_sort = st.selectbox("Sort by",
                                   ["Name", "Most pending", "Highest contributed", "Highest outstanding"],
                                   key="rep_sort")
    with f4:
        report_search = st.text_input("Search member", placeholder="Type a name…", key="rep_search")

    report_month_pos = months.index(report_month)
    report_mtd = months[: report_month_pos + 1]
    report_unpaid = members[report_mtd].le(0).sum(axis=1)

    rep = members[["Name", "Status", "Registration fee"]].copy()
    rep["Paid months"] = members[report_mtd].gt(0).sum(axis=1)
    rep["Unpaid months"] = report_unpaid.values
    rep["Contributed"] = members[months].sum(axis=1)
    rep["Outstanding"] = report_unpaid.values * fee
    rep["This month"] = members[report_month].map(lambda a: "Paid" if a > 0 else "Pending")

    if report_status == "Paid this month":
        rep = rep[rep["This month"] == "Paid"]
    elif report_status == "Pending this month":
        rep = rep[rep["This month"] == "Pending"]
    elif report_status == "Has any pending":
        rep = rep[rep["Unpaid months"] > 0]

    if report_search.strip():
        rep = rep[rep["Name"].str.contains(report_search.strip(), case=False, na=False)]

    if report_sort == "Most pending":
        rep = rep.sort_values("Unpaid months", ascending=False)
    elif report_sort == "Highest contributed":
        rep = rep.sort_values("Contributed", ascending=False)
    elif report_sort == "Highest outstanding":
        rep = rep.sort_values("Outstanding", ascending=False)
    else:
        rep = rep.sort_values("Name")

    def clean_val(v):
        if v is None:
            return "—"
        try:
            if pd.isna(v):
                return "—"
        except Exception:
            pass
        return str(v)

    def clean_rows(df):
        return [[clean_val(c) for c in row] for row in df.astype(object).values.tolist()]

    pending_filtered = []
    for _, r in rep.iterrows():
        if r["Unpaid months"] > 0:
            um = [m for m in report_mtd if float(members.loc[members["Name"] == r["Name"], m].iloc[0]) <= 0]
            pending_filtered.append([
                r["Name"], str(int(r["Unpaid months"])),
                ", ".join(month_label(m) for m in um),
                f"{r['Outstanding']:,.2f}",
            ])

    gold_rows = []
    for p in positions:
        gold_rows.append([
            p["Holding"], f"{p['Weight']:g}", f"{p['Rate']:.2f}",
            f"{p['Purchase rate']:.2f}", f"{p['Cost']:,.2f}",
            f"{p['Value']:,.2f}", f"{p['P/L']:+,.2f}",
        ])

    ledger_rows = []
    for label, key in [
        ("Balance", "balance"), ("Total collection", "total collection"),
        ("Total outstanding", "total outstanding"), ("Registration fees", "reg. fee"),
        ("Meeting expenses", "meeting exp."), ("Gold", "gold"),
        ("Kuri", "kuri"), ("Rounding", "rounding"),
    ]:
        v = data["ledger"].get(key)
        ledger_rows.append([label, f"{v:,.2f}" if v is not None else "Not listed"])

    monthly_rows = []
    for _, r in data["monthly"].iterrows():
        monthly_rows.append([
            month_label(r["Month"]),
            f"{r['Collected (BHD)']:,.2f}",
            str(int(r["Paid members"])),
            f"{r['Expected (BHD)']:,.2f}",
        ])

    f_total = len(rep)
    f_paid = int((members[report_month] > 0).sum()) if f_total else 0
    f_due = int(rep["Unpaid months"].gt(0).sum())
    f_collected = float(rep["Contributed"].sum())

    st.html(f"""
    <section class="khair-kpi-row">
      <div class="khair-kpi primary" style="--i:0">
        <div class="head"><div class="label">Members shown</div><div class="ic">👥</div></div>
        <div class="value"><span>{f_total}</span></div>
        <div class="hint">Filtered · {month_label(report_month)}</div>
      </div>
      <div class="khair-kpi" style="--i:1">
        <div class="head"><div class="label">Contributed</div><div class="ic">✦</div></div>
        <div class="value"><span class="cur">BHD</span><span>{f_collected:,.2f}</span></div>
        <div class="hint">Sum of shown members</div>
      </div>
      <div class="khair-kpi danger" style="--i:2">
        <div class="head"><div class="label">With pending</div><div class="ic">!</div></div>
        <div class="value"><span>{f_due}</span></div>
        <div class="hint">Members with outstanding</div>
      </div>
      <div class="khair-kpi warn" style="--i:3">
        <div class="head"><div class="label">Outstanding</div><div class="ic">◆</div></div>
        <div class="value"><span class="cur">BHD</span><span>{float(rep['Outstanding'].sum()):,.2f}</span></div>
        <div class="hint">Sum of shown members</div>
      </div>
    </section>
    """)

    sub_label = f"{month_label(report_month)} · {report_status}"
    rep_cols = ["Name", "Status", "Registration fee", "Paid months", "Unpaid months", "Contributed", "Outstanding", "This month"]
    rep_rows = clean_rows(rep[rep_cols])

    reports = [
        {
            "icon": "👥", "title": "Filtered Member Report",
            "desc": f"Members matching current filters ({sub_label}).",
            "file": f"khair-members-{report_month.lower()}.pdf",
            "pdf": lambda: make_pdf("Filtered Member Report", sub_label,
                [("Members", rep_cols, rep_rows or [["No rows"] * len(rep_cols)])],
                kpis=[("Shown", str(f_total), CHERRY_BRIGHT),
                      ("Contributed", f"{f_collected:,.0f}", GREEN),
                      ("Outstanding", f"{float(rep['Outstanding'].sum()):,.0f}", RED),
                      ("Pending", str(f_due), AMBER)]),
        },
        {
            "icon": "📅", "title": "Monthly Collections",
            "desc": "Monthly totals vs target across all months.",
            "file": "khair-monthly-collections.pdf",
            "pdf": lambda: make_pdf("Monthly Collections", month_label(report_month),
                [("Monthly totals", ["Month", "Collected (BHD)", "Paid", "Expected (BHD)"], monthly_rows)]),
        },
        {
            "icon": "💰", "title": "Fund Ledger",
            "desc": "Balance, collection, outstanding, expenses, gold, kuri.",
            "file": "khair-ledger.pdf",
            "pdf": lambda: make_pdf("Fund Ledger", month_label(report_month),
                [("Ledger", ["Item", "Amount (BHD)"], ledger_rows)]),
        },
        {
            "icon": "◆", "title": "Gold Portfolio",
            "desc": "Holdings, live rate, purchase cost, value, P/L.",
            "file": "khair-gold.pdf",
            "pdf": lambda: make_pdf("Gold Portfolio",
                f"{month_label(report_month)} · {gold['rate_date'] if gold else 'unavailable'}",
                [("Gold", ["Holding", "Weight (g)", "Live/g", "Buy/g", "Cost", "Value", "P/L"],
                  gold_rows or [["No gold data", "—", "—", "—", "—", "—", "—"]])]),
        },
        {
            "icon": "⏳", "title": "Pending Members",
            "desc": "Members with pending months up to selected month.",
            "file": f"khair-pending-{report_month.lower()}.pdf",
            "pdf": lambda: make_pdf("Pending Members", sub_label,
                [("Pending", ["Member", "Months", "Pending month names", "Amount due"],
                  pending_filtered or [["None", "0", "—", "0.00"]])]),
        },
        {
            "icon": "📊", "title": "Complete Summary",
            "desc": "All-in-one: KPIs, monthly totals, ledger, pending, gold.",
            "file": f"khair-summary-{report_month.lower()}.pdf",
            "pdf": lambda: make_pdf("Complete Summary", month_label(report_month), [
                ("KPIs", ["Metric", "Value"], [
                    ["Members shown", str(f_total)],
                    ["Total collected", f"{total_collected:,.2f}"],
                    [f"{month_label(report_month)} collected", f"{month_collected:,.2f}"],
                    ["Current outstanding", f"{due_amount:,.2f}"],
                    ["Gold P/L", f"{gold_pnl:+,.2f}"],
                ]),
                ("Monthly totals", ["Month", "Collected (BHD)", "Paid", "Expected (BHD)"], monthly_rows),
                ("Fund ledger", ["Item", "Amount (BHD)"], ledger_rows),
                ("Pending", ["Member", "Months", "Pending months", "Amount due"],
                  pending_filtered or [["None", "0", "—", "0.00"]]),
                ("Gold", ["Holding", "Weight (g)", "Live/g", "Buy/g", "Cost", "Value", "P/L"],
                  gold_rows or [["No gold data", "—", "—", "—", "—", "—", "—"]]),
            ],
            kpis=[("Collected", f"{total_collected:,.0f}", CHERRY_BRIGHT),
                  ("Outstanding", f"{due_amount:,.0f}", RED),
                  ("Active", str(active_total), GREEN),
                  ("Gold P/L", f"{gold_pnl:+,.0f}", AMBER)]),
        },
        {
            "icon": "💬", "title": "Group Update Card",
            "desc": "WhatsApp-ready summary as a PDF card.",
            "file": f"khair-group-update-{report_month.lower()}.pdf",
            "pdf": lambda: make_pdf("Group Update", month_label(report_month),
                [("Summary", ["Line", ""], [
                    ["Fund", "Khair Group Fund"],
                    ["Month", month_label(report_month)],
                    ["Total collected", f"BHD {total_collected:,.2f}"],
                    ["This month", f"BHD {month_collected:,.2f} ({paid}/{active_total} active)"],
                    ["Outstanding", f"{due_count} members · BHD {due_amount:,.2f}"],
                    ["Gold P/L", f"{gold_pnl:+,.2f}"],
                    ["IBAN", data.get("iban_no", "") or "Not listed"],
                ])]),
        },
        {
            "icon": "📈", "title": "Trend & Comparison",
            "desc": "Monthly collected vs expected target.",
            "file": "khair-trends.pdf",
            "pdf": lambda: make_pdf("Trend & Comparison", month_label(report_month),
                [("Trend", ["Month", "Collected", "Paid", "Expected"], monthly_rows)]),
        },
    ]

    st.html('<div class="khair-grid-3">')
    for i, r in enumerate(reports):
        with st.container():
            st.html(f"""
            <div class="khair-report-tile" style="--i:{i}">
              <div class="icon">{r['icon']}</div>
              <div class="t-title">{r['title']}</div>
              <div class="t-desc">{r['desc']}</div>
            </div>
            """)
            st.download_button(
                "📄 Download PDF",
                data=r["pdf"](),
                file_name=r["file"],
                mime="application/pdf",
                key=f"dl_pdf_{i}",
                use_container_width=True,
            )
    st.html('</div>')

    st.html('<div class="khair-eyebrow" style="margin-top:24px">CSV downloads</div>')
    csv1, csv2, csv3 = st.columns(3)
    with csv1:
        st.download_button(
            "📥 Members CSV",
            data=rep.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"khair-members-{report_month.lower()}.csv",
            mime="text/csv", use_container_width=True,
        )
    with csv2:
        st.download_button(
            "📥 Monthly CSV",
            data=data["monthly"].to_csv(index=False).encode("utf-8-sig"),
            file_name=f"khair-monthly-{report_month.lower()}.csv",
            mime="text/csv", use_container_width=True,
        )
    with csv3:
        ledger_csv = "\n".join(f"{k},{v}" for k, v in data["ledger"].items()).encode("utf-8")
        st.download_button(
            "📥 Ledger CSV",
            data=ledger_csv,
            file_name=f"khair-ledger-{report_month.lower()}.csv",
            mime="text/csv", use_container_width=True,
        )

    st.markdown("### Preview")
    st.dataframe(rep, hide_index=True, use_container_width=True)