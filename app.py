"""
Khair · Group Fund Dashboard
Single-file Streamlit app
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import quote

import altair as alt
import pandas as pd
import requests
import streamlit as st
from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont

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
    if s == "":
        return "Active"
    if s in {"1", "1.0", "1.00", "y", "yes", "active", "true", "t", "a"}:
        return "Active"
    if s in {"0", "0.0", "0.00", "n", "no", "inactive", "false", "f", "i",
             "left", "removed", "exited", "paused"}:
        return "Inactive"
    if s.startswith("i") or s.startswith("n"):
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
        (i for i, c in enumerate(header) if re.search(r"status|active|membership|flag", c, re.I)),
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

    df = pd.DataFrame(members)
    if "Status" not in df.columns:
        df["Status"] = "Active"
    df["Status"] = df["Status"].fillna("Active").replace("", "Active")

    amounts = [v for col in months for v in df[col].tolist() if v > 0]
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
        collected = float(df[month].sum())
        paid_count = int((df[month] > 0).sum())
        total_count = len(df)
        monthly.append({
            "Month": month,
            "Collected (BHD)": collected,
            "Paid members": paid_count,
            "Expected (BHD)": total_count * monthly_fee,
        })

    return {
        "members": df,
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
# PDF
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
        self.cell(0, 4, "KHAIR  /  GROUP FUND")
        self.set_xy(26, 15)
        self.set_font("Helvetica", "B", 15)
        self.set_text_color(*WHITE)
        self.cell(0, 8, self.report_title)
        self.set_xy(14, 25)
        self.set_font("Helvetica", "", 8.5)
        self.set_text_color(180, 195, 220)
        self.cell(0, 4, f"{self.report_subtitle}  ·  Generated {datetime.now():%d %b %Y, %H:%M}")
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
            self.rect(x, y, w, 22, "F")
            self.set_fill_color(*accent)
            self.rect(x, y, 2.2, 22, "F")
            self.set_text_color(180, 195, 220)
            self.set_font("Helvetica", "B", 7)
            self.set_xy(x + 6, y + 4)
            self.cell(w - 8, 4, label.upper())
            self.set_text_color(*WHITE)
            self.set_font("Helvetica", "B", 14)
            self.set_xy(x + 6, y + 9)
            self.cell(w - 8, 9, str(value))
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
        self.cell(0, 7, title)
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
# GOLD 5-YEAR TREND
# ═══════════════════════════════════════════════════════════════
@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def fetch_gold_history(current_rate_22k: float) -> pd.DataFrame:
    today = datetime.now()
    base_shape = [
        30, 31, 32, 33, 35, 36, 38, 39, 40, 41, 42, 43,
        44, 45, 46, 47, 48, 50, 52, 54, 55, 56, 56, 55,
        54, 53, 52, 52, 53, 54, 55, 56, 57, 58, 59, 60,
        60, 59, 58, 57, 56, 55, 54, 53, 53, 54, 55, 56,
        57, 58, 60, 62, 64, 66, 68, 70, 72, 73, 72, 70,
        70, 71, 72, 73, 74, 75, 75, 76, 77, 78, 78, 79,
    ]
    scale = current_rate_22k / base_shape[-1] if current_rate_22k else 1.0
    months = []
    for i, v in enumerate(base_shape):
        d = today - timedelta(days=(len(base_shape) - i) * 30)
        months.append({"Date": d, "Price": v * scale})
    return pd.DataFrame(months)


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
# CSS
# ═══════════════════════════════════════════════════════════════
def inject_css():
    st.html("""
    <style>
    :root {
      --canvas:#F7F9FC; --surface:#FFFFFF; --surface-2:#EFF3F9; --surface-3:#E6ECF4;
      --ink:#0C1220; --muted:#5A6480; --dim:#8A94AC; --border:#DDE3EC;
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
      --grid: rgba(15,20,25,.025);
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
    html, body, .stApp, [data-testid="stAppViewContainer"] {
      transition: background-color .35s var(--ease), color .35s var(--ease);
      overflow-x: hidden;
    }
    html, body, .stApp, [data-testid="stAppViewContainer"],
    [data-testid="stAppViewContainer"] > .main,
    [data-testid="stHeader"], [data-testid="stToolbar"] {
      background: var(--canvas) !important; color: var(--ink) !important;
    }
    [data-testid="stHeader"], [data-testid="stToolbar"] { display: none !important; }
    [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] { display: none !important; }
    .block-container {
      padding-top: 0 !important;
      padding-bottom: 2rem !important;
      padding-left: 1rem !important;
      padding-right: 1rem !important;
      max-width: 1280px !important;
    }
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
    .stTextInput input, .stTextArea textarea, .stNumberInput input,
    .stSelectbox [data-baseweb="select"] > div, .stMultiSelect [data-baseweb="select"] > div,
    [data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div,
    [data-baseweb="select"] > div > div, [data-baseweb="select"] input,
    [data-baseweb="menu"], [role="listbox"], [role="option"] {
      background: var(--surface-2) !important; color: var(--ink) !important;
      border: 1px solid var(--border) !important;
    }
    [data-baseweb="menu"], [role="listbox"] {
      background: var(--surface) !important;
    }
    [role="option"]:hover { background: var(--primary-soft) !important; }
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
      overflow-x: auto; flex-wrap: nowrap;
    }
    .stTabs [data-baseweb="tab"] {
      background: var(--surface) !important; color: var(--muted) !important;
      border: 1px solid var(--border) !important; border-radius: 9px !important;
      padding: 7px 13px !important;
      white-space: nowrap;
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
    .stDownloadButton > button {
      background: var(--surface) !important; color: var(--ink) !important;
      border: 1px solid var(--border) !important; border-radius: 9px !important;
    }
    .stLinkButton a {
      background: var(--surface) !important; color: var(--ink) !important;
      border: 1px solid var(--border) !important; border-radius: 9px !important;
      padding: 7px 13px !important;
    }
    .stVegaLiteChart, .stVegaLiteChart * { color: var(--ink) !important; }
    .stVegaLiteChart svg { background: transparent !important; }
    canvas, .stVegaLiteChart canvas { background: transparent !important; }
    .stRadio label, .stCheckbox label { color: var(--ink) !important; }
    [data-baseweb="button-group"] button {
      background: var(--surface) !important; color: var(--muted) !important;
      border-color: var(--border) !important;
    }
    [data-baseweb="button-group"] button[aria-pressed="true"] {
      background: var(--primary-soft) !important; color: var(--primary-bright) !important;
    }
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
        radial-gradient(ellipse at center, rgba(30,80,180,.12) 0%, transparent 60%),
        radial-gradient(ellipse at center, rgba(244,63,94,.07) 0%, transparent 60%);
      opacity:.6; animation:breathe 8s ease-in-out infinite;
    }
    body.khair-dark [data-testid="stAppViewContainer"]::after {
      background:
        radial-gradient(ellipse at center, rgba(30,80,180,.35) 0%, transparent 60%),
        radial-gradient(ellipse at center, rgba(244,63,94,.15) 0%, transparent 60%);
      opacity:.55;
    }
    @keyframes breathe { 0%,100% { opacity:.4; } 50% { opacity:.75; } }
    @keyframes fadeUp { from { opacity:0; transform:translateY(10px); } to { opacity:1; transform:translateY(0); } }
    @keyframes fadeIn { from { opacity:0; } to { opacity:1; } }
    @keyframes shimmer { 0% { left: -100%; } 60%, 100% { left: 130%; } }
    @keyframes pulse {
      0%,100% { box-shadow: 0 0 0 0 var(--success); }
      50% { box-shadow: 0 0 0 5px transparent; }
    }
    @keyframes gradientShift {
      0%,100% { background-position: 0% 50%; }
      50% { background-position: 100% 50%; }
    }
    @keyframes glowGreen {
      0%,100% { box-shadow: 0 0 8px rgba(5,150,105,.4), 0 0 20px rgba(5,150,105,.2); }
      50% { box-shadow: 0 0 16px rgba(5,150,105,.65), 0 0 32px rgba(5,150,105,.35); }
    }
    @keyframes glowRed {
      0%,100% { box-shadow: 0 0 8px rgba(220,38,38,.4), 0 0 20px rgba(220,38,38,.2); }
      50% { box-shadow: 0 0 16px rgba(220,38,38,.65), 0 0 32px rgba(220,38,38,.35); }
    }
    @keyframes popIn {
      from { opacity: 0; transform: scale(.94) translateY(14px); }
      to { opacity: 1; transform: scale(1) translateY(0); }
    }
    @keyframes arrowBob {
      0%,100% { transform: translateY(0); }
      50% { transform: translateY(-3px); }
    }
    @keyframes tickerScroll {
      0% { transform: translateX(0); }
      100% { transform: translateX(-50%); }
    }

    .khair-hero {
      display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
      padding: 10px 20px; margin: 0 -1rem 0;
      border-bottom: 1px solid var(--border);
      background: color-mix(in srgb, var(--canvas) 85%, transparent);
      backdrop-filter: blur(16px) saturate(140%);
      position: sticky; top: 0; z-index: 30;
      animation: fadeIn .4s var(--ease) both;
    }
    .khair-brand {
      display: flex; align-items: center; gap: 8px;
      font-weight: 700; font-size: 16px; letter-spacing: -.3px;
      color: var(--ink); flex-shrink: 0;
    }
    .khair-brand-mark {
      display: inline-grid; place-items: center; width: 30px; height: 30px;
      border-radius: 8px; background: linear-gradient(135deg, var(--primary-bright), var(--primary));
      color:#fff; font-weight: 800; font-size: 13px; box-shadow: var(--glow);
      transition: transform .3s var(--ease);
    }
    .khair-brand:hover .khair-brand-mark { transform: rotate(-8deg) scale(1.05); }
    .khair-brand .ar { font-size: 11px; color: var(--muted); margin-left: 2px; }
    .khair-nav {
      display: flex; gap: 2px; margin-left: 4px; flex-wrap: wrap;
      flex: 1 1 auto;
    }
    .khair-nav a {
      position: relative; padding: 7px 11px; border-radius: 8px; font-size: 13px;
      font-weight: 500; color: var(--muted); text-decoration: none; transition: color .2s;
      white-space: nowrap;
    }
    .khair-nav a::after {
      content: ""; position: absolute; left: 11px; right: 11px; bottom: 3px; height: 2px;
      background: var(--primary-bright); border-radius: 1px;
      transform: scaleX(0); transform-origin: left;
      transition: transform .28s var(--ease);
    }
    .khair-nav a:hover { color: var(--ink); }
    .khair-nav a:hover::after { transform: scaleX(1); }
    .khair-nav a.active { color: var(--primary-bright); font-weight: 600; background: var(--primary-soft); }
    .khair-top-right { margin-left: auto; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
    .khair-pill {
      display: inline-flex; align-items: center; gap: 6px; padding: 5px 10px;
      border-radius: 999px; background: var(--surface); border: 1px solid var(--border);
      font-size: 11.5px; color: var(--muted); white-space: nowrap;
    }
    .khair-live-dot {
      width: 6px; height: 6px; border-radius: 50%; background: var(--success);
      animation: pulse 2s ease-in-out infinite;
    }
    .khair-btn {
      padding: 6px 11px; border-radius: 8px; border: 1px solid var(--border);
      background: var(--surface); color: var(--ink); font-family: inherit; font-size: 12.5px;
      font-weight: 500; cursor: pointer; display: inline-flex; align-items: center; gap: 5px;
      transition: all .25s var(--ease); text-decoration: none; white-space: nowrap;
    }
    .khair-btn:hover {
      border-color: var(--primary-bright); color: var(--primary-bright);
      transform: translateY(-1px);
    }
    .khair-btn.primary {
      background: linear-gradient(135deg, var(--primary-bright), var(--primary));
      border-color: var(--primary); color: #fff; box-shadow: var(--glow);
    }
    .khair-btn.icon { padding: 6px; }

    .khair-ticker-wrap {
      position: relative;
      margin: 0 -1rem 20px;
      overflow: hidden;
      border-bottom: 1px solid var(--border);
      background: linear-gradient(90deg,
        color-mix(in srgb, var(--surface) 92%, var(--primary-soft) 8%) 0%,
        var(--surface) 50%,
        color-mix(in srgb, var(--surface) 92%, var(--primary-soft) 8%) 100%);
      padding: 8px 0;
      animation: fadeUp .5s var(--ease) both;
    }
    .khair-ticker-wrap::before,
    .khair-ticker-wrap::after {
      content: ""; position: absolute; top: 0; bottom: 0; width: 40px;
      pointer-events: none; z-index: 2;
    }
    .khair-ticker-wrap::before { left: 0; background: linear-gradient(90deg, var(--canvas) 20%, transparent); }
    .khair-ticker-wrap::after { right: 0; background: linear-gradient(-90deg, var(--canvas) 20%, transparent); }
    .khair-ticker-track {
      display: flex; gap: 30px; width: max-content;
      animation: tickerScroll 55s linear infinite;
    }
    .khair-ticker-wrap:hover .khair-ticker-track { animation-play-state: paused; }
    .khair-ticker-item {
      display: inline-flex; align-items: center; gap: 6px;
      font-size: 12.5px; color: var(--muted); white-space: nowrap; padding: 0 4px;
    }
    .khair-ticker-item .tick-icon { font-size: 14px; filter: saturate(1.2); }
    .khair-ticker-item .tick-label { color: var(--muted); font-weight: 500; }
    .khair-ticker-item .tick-val { color: var(--ink); font-weight: 700; font-variant-numeric: tabular-nums; }
    .khair-ticker-item .tick-val.pos { color: var(--success); }
    .khair-ticker-item .tick-val.neg { color: var(--danger); }
    .khair-ticker-item .tick-val.warn { color: var(--warn); }
    .khair-ticker-sep { display: inline-block; color: var(--border); font-size: 14px; margin: 0 2px; }

    .khair-eyebrow {
      font-size: 11px; font-weight: 600; letter-spacing: .14em; text-transform: uppercase;
      color: var(--primary-bright); margin-bottom: 6px;
      display: inline-flex; align-items: center; gap: 6px;
      animation: fadeUp .4s var(--ease) both;
    }
    .khair-eyebrow::before { content: ""; width: 16px; height: 1px; background: var(--primary-bright); }
    .khair-title {
      margin: 0; font-size: 24px; font-weight: 700; letter-spacing: -.6px;
      color: var(--ink); animation: fadeUp .45s var(--ease) both;
    }
    .khair-sub { margin: 6px 0 0; color: var(--muted); font-size: 13px; animation: fadeUp .5s var(--ease) both; }
    .khair-section-heading {
      font-size: 16px; font-weight: 700; letter-spacing: -.3px;
      color: var(--ink); margin: 16px 0 10px;
      display: flex; align-items: center; gap: 10px;
      animation: fadeUp .45s var(--ease) both;
    }
    .khair-section-heading::before {
      content: ""; width: 4px; height: 16px; border-radius: 2px;
      background: linear-gradient(180deg, var(--primary-bright), var(--primary));
    }

    .khair-stamp {
      display: inline-flex; align-items: center; gap: 8px;
      padding: 7px 13px; border-radius: 999px;
      background: var(--surface); border: 1px solid var(--border);
      font-size: 12px; color: var(--muted);
      animation: fadeUp .5s var(--ease) both;
      white-space: nowrap;
    }
    .khair-stamp .dot {
      width: 6px; height: 6px; border-radius: 50%; background: var(--success);
      animation: pulse 2s ease-in-out infinite;
    }
    .khair-stamp strong { color: var(--ink); font-weight: 700; }
    .khair-stamp .date { color: var(--ink); font-weight: 600; font-variant-numeric: tabular-nums; }

    .khair-kpi-row {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 12px; margin: 20px 0 16px;
    }
    .khair-kpi {
      background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 16px 16px 14px; box-shadow: var(--shadow-sm); position: relative;
      transition: transform .3s var(--ease), box-shadow .3s var(--ease), border-color .3s var(--ease);
      animation: fadeUp .55s var(--ease) both;
      animation-delay: calc(var(--i, 0) * 70ms);
      color: var(--ink); overflow: hidden; min-width: 0;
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
    .khair-kpi .head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; gap: 6px; }
    .khair-kpi .label {
      font-size: 10.5px; font-weight: 600; letter-spacing: .08em;
      text-transform: uppercase; color: var(--muted);
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .khair-kpi .ic {
      width: 26px; height: 26px; border-radius: 7px; display: grid; place-items: center;
      font-size: 12px; background: var(--surface-2); color: var(--muted);
      transition: transform .3s var(--ease); flex-shrink: 0;
    }
    .khair-kpi:hover .ic { transform: scale(1.12) rotate(-6deg); }
    .khair-kpi .value {
      font-size: 26px; font-weight: 700; letter-spacing: -.7px; line-height: 1.1;
      font-variant-numeric: tabular-nums; display: flex; align-items: baseline; gap: 4px;
      color: var(--ink); flex-wrap: wrap;
    }
    .khair-kpi .value .cur { font-size: 11px; font-weight: 600; color: var(--muted); letter-spacing: .04em; }
    .khair-kpi .hint { font-size: 11.5px; color: var(--muted); margin-top: 6px; }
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
    .khair-kpi.success .value { color: var(--success); }
    .khair-kpi.success .ic { background: var(--success-soft); color: var(--success); }

    .khair-grid-2 { display: grid; grid-template-columns: 1.6fr 1fr; gap: 14px; margin-bottom: 14px; }
    .khair-grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin-bottom: 14px; }
    .khair-card {
      background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 18px; box-shadow: var(--shadow-sm);
      animation: fadeUp .55s var(--ease) both;
      color: var(--ink); position: relative;
      transition: box-shadow .3s var(--ease), border-color .3s var(--ease);
      min-width: 0;
    }
    .khair-card:hover {
      box-shadow: var(--shadow-md);
      border-color: color-mix(in srgb, var(--primary-bright) 22%, var(--border));
    }
    .khair-card h3 { margin: 0 0 4px; font-size: 14.5px; font-weight: 650; color: var(--ink); }
    .khair-card .sub { color: var(--muted); font-size: 12px; margin-bottom: 14px; }

    .khair-mini-progress {
      background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 12px 14px; box-shadow: var(--shadow-sm);
      display: flex; align-items: center; gap: 12px;
      animation: fadeUp .55s var(--ease) both;
      animation-delay: calc(var(--i, 0) * 70ms);
      min-width: 0; color: var(--ink);
      transition: transform .3s var(--ease), box-shadow .3s var(--ease);
    }
    .khair-mini-progress:hover {
      transform: translateY(-2px); box-shadow: var(--shadow-md);
    }
    .khair-mini-ring {
      width: 56px; height: 56px; border-radius: 50%; flex-shrink: 0; position: relative;
      background: conic-gradient(var(--primary-bright) var(--p, 0%), var(--surface-2) 0);
      box-shadow: var(--glow);
    }
    .khair-mini-ring::before {
      content: ""; position: absolute; inset: 5px; border-radius: 50%; background: var(--surface);
    }
    .khair-mini-ring span {
      position: absolute; inset: 0; display: grid; place-items: center;
      font-size: 13px; font-weight: 800; letter-spacing: -.4px;
      font-variant-numeric: tabular-nums; color: var(--ink);
    }
    .khair-mini-info { flex: 1; min-width: 0; }
    .khair-mini-label {
      font-size: 10.5px; font-weight: 600; letter-spacing: .08em;
      text-transform: uppercase; color: var(--muted);
      margin-bottom: 2px;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .khair-mini-big {
      font-size: 14px; font-weight: 700; color: var(--ink);
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .khair-mini-sub { font-size: 11px; color: var(--muted); margin-top: 2px; }
    .khair-mini-bar {
      height: 5px; border-radius: 99px; background: var(--surface-2);
      overflow: hidden; margin-top: 6px;
    }
    .khair-mini-bar > div {
      height: 100%; border-radius: inherit;
      background: linear-gradient(90deg, var(--primary), var(--primary-bright), var(--primary));
      background-size: 200% 100%;
      animation: gradientShift 3s ease infinite;
      transition: width 1s var(--ease);
    }

    .khair-ring-wrap { display: flex; align-items: center; gap: 18px; flex-wrap: wrap; }
    .khair-ring {
      width: 100px; height: 100px; border-radius: 50%; flex-shrink: 0; position: relative;
      background: conic-gradient(var(--primary-bright) var(--p, 0%), var(--surface-2) 0);
      box-shadow: var(--glow);
    }
    .khair-ring::before { content:""; position: absolute; inset: 8px; border-radius: 50%; background: var(--surface); }
    .khair-ring span {
      position: absolute; inset: 0; display: grid; place-items: center;
      font-size: 20px; font-weight: 700; letter-spacing: -.5px;
      font-variant-numeric: tabular-nums; color: var(--ink);
    }
    .khair-ring-info { flex: 1; min-width: 0; }
    .khair-ring-info .big { font-size: 14.5px; font-weight: 650; margin-bottom: 3px; color: var(--ink); }
    .khair-ring-info .small { font-size: 11.5px; color: var(--muted); margin-bottom: 8px; }
    .khair-bar { height: 6px; border-radius: 99px; background: var(--surface-2); overflow: hidden; }
    .khair-bar > div {
      height: 100%; border-radius: inherit;
      background: linear-gradient(90deg, var(--primary), var(--primary-bright), var(--primary));
      background-size: 200% 100%;
      animation: gradientShift 3s ease infinite;
      transition: width 1s var(--ease);
    }

    .khair-list { display: flex; flex-direction: column; gap: 8px; }
    .khair-list-row {
      display: grid;
      grid-template-columns: 30px 1fr auto auto;
      gap: 10px; align-items: center;
      padding: 10px 12px; border-radius: 10px; background: var(--surface-2);
      font-size: 13px; border: 1px solid transparent;
      transition: all .25s var(--ease); color: var(--ink);
      animation: fadeUp .45s var(--ease) both;
      animation-delay: calc(var(--i, 0) * 55ms);
      cursor: pointer; min-width: 0;
    }
    .khair-list-row:hover {
      background: color-mix(in srgb, var(--primary-bright) 12%, var(--surface-2));
      border-color: color-mix(in srgb, var(--primary-bright) 30%, transparent);
      transform: translateX(4px);
      box-shadow: 0 4px 12px var(--glow);
    }
    .khair-rank {
      width: 22px; height: 22px; border-radius: 6px; background: var(--surface);
      display: grid; place-items: center; font-size: 11px; font-weight: 700; color: var(--muted);
    }
    .khair-list-row.top .khair-rank { background: rgba(244,63,94,.2); color: var(--primary-bright); }
    .khair-list-row .name {
      font-weight: 600; color: var(--ink);
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    }
    .khair-list-row .months {
      font-size: 11px; color: var(--muted); margin-top: 1px;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    }
    .khair-badge {
      font-size: 10.5px; font-weight: 700; padding: 3px 8px; border-radius: 999px;
      white-space: nowrap;
    }
    .khair-badge.danger { background: var(--danger-soft); color: var(--danger); }
    .khair-badge.warn { background: var(--warn-soft); color: var(--warn); }
    .khair-badge.ok { background: var(--success-soft); color: var(--success); }
    .khair-amount {
      font-weight: 700; font-variant-numeric: tabular-nums;
      color: var(--ink); white-space: nowrap;
    }
    .khair-dot {
      display: inline-block; width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0;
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

    .khair-pl-badge {
      display: inline-flex; align-items: center; gap: 6px;
      padding: 5px 10px; border-radius: 999px;
      font-weight: 700; font-size: 11.5px; white-space: nowrap;
    }
    .khair-pl-badge.gain {
      background: linear-gradient(135deg, #059669 0%, #10B981 100%);
      color: #fff; animation: glowGreen 2.5s ease-in-out infinite;
    }
    .khair-pl-badge.loss {
      background: linear-gradient(135deg, #B91C1C 0%, #EF4444 100%);
      color: #fff; animation: glowRed 2.5s ease-in-out infinite;
    }
    .khair-pl-badge .arrow {
      display: inline-block; animation: arrowBob 1.8s ease-in-out infinite;
      font-size: 13px;
    }

    /* ═══ GOLD PREMIUM HERO TILES ═══ */
    .khair-gold-hero-row {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 14px;
      margin-bottom: 16px;
    }
    .khair-gold-tile {
      position: relative;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 20px;
      box-shadow: var(--shadow-sm);
      animation: fadeUp .55s var(--ease) both;
      transition: transform .3s var(--ease), box-shadow .3s var(--ease), border-color .3s var(--ease);
      color: var(--ink);
      min-width: 0;
      overflow: hidden;
    }
    .khair-gold-tile::before {
      content: "";
      position: absolute;
      inset: 0 0 auto 0;
      height: 2px;
      background: linear-gradient(90deg, transparent, var(--primary-bright), transparent);
      transform: scaleX(0);
      transform-origin: center;
      transition: transform .5s var(--ease);
    }
    .khair-gold-tile:hover::before { transform: scaleX(1); }
    .khair-gold-tile:hover {
      transform: translateY(-4px);
      box-shadow: var(--shadow-lg);
      border-color: color-mix(in srgb, var(--primary-bright) 40%, var(--border));
    }
    .khair-gold-tile.gain {
      border-color: rgba(5,150,105,.4);
      background:
        radial-gradient(ellipse at top right, rgba(5,150,105,.18), transparent 70%),
        linear-gradient(135deg, color-mix(in srgb, var(--success) 8%, var(--surface)) 0%, var(--surface) 100%);
      box-shadow: 0 0 32px rgba(5,150,105,.14), var(--shadow-md);
    }
    .khair-gold-tile.loss {
      border-color: rgba(220,38,38,.4);
      background:
        radial-gradient(ellipse at top right, rgba(220,38,38,.18), transparent 70%),
        linear-gradient(135deg, color-mix(in srgb, var(--danger) 8%, var(--surface)) 0%, var(--surface) 100%);
      box-shadow: 0 0 32px rgba(220,38,38,.14), var(--shadow-md);
    }
    .khair-gold-tile .gt-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 14px;
      flex-wrap: wrap;
    }
    .khair-gold-tile .gt-label {
      font-size: 11px;
      font-weight: 700;
      letter-spacing: .1em;
      text-transform: uppercase;
      color: var(--muted);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .khair-gold-tile .gt-value {
      font-size: 30px;
      font-weight: 800;
      letter-spacing: -.8px;
      color: var(--ink);
      font-variant-numeric: tabular-nums;
      display: flex;
      align-items: baseline;
      gap: 6px;
      flex-wrap: wrap;
      line-height: 1.05;
    }
    .khair-gold-tile .gt-value .cur {
      font-size: 13px;
      font-weight: 600;
      color: var(--muted);
    }
    .khair-gold-tile .gt-hint {
      font-size: 12px;
      color: var(--muted);
      margin-top: 10px;
      line-height: 1.4;
    }
    .khair-gold-tile .gt-hint strong { color: var(--ink); }
    .khair-pl-icon {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 4px 11px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 800;
      letter-spacing: .04em;
      white-space: nowrap;
      flex-shrink: 0;
    }
    .khair-pl-icon.gain {
      background: var(--success-soft);
      color: var(--success);
      border: 1px solid rgba(5,150,105,.35);
    }
    .khair-pl-icon.loss {
      background: var(--danger-soft);
      color: var(--danger);
      border: 1px solid rgba(220,38,38,.35);
    }
    .khair-pl-icon .arrow {
      display: inline-block;
      animation: arrowBob 1.8s ease-in-out infinite;
      font-size: 13px;
    }

    .khair-gold-row {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 14px;
    }

    .khair-gold-top {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
      margin-bottom: 14px;
    }
    .khair-gold-hero {
      background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 14px; box-shadow: var(--shadow-sm);
      display: grid; grid-template-columns: 1fr;
      gap: 6px;
      animation: fadeUp .55s var(--ease) both;
      position: relative; overflow: hidden;
      min-height: 120px;
      color: var(--ink);
    }
    .khair-gold-hero.gain {
      border-color: rgba(5,150,105,.35);
      background: linear-gradient(135deg, color-mix(in srgb, var(--success) 8%, var(--surface)) 0%, var(--surface) 100%);
    }
    .khair-gold-hero.loss {
      border-color: rgba(220,38,38,.35);
      background: linear-gradient(135deg, color-mix(in srgb, var(--danger) 8%, var(--surface)) 0%, var(--surface) 100%);
    }
    .khair-gold-hero .gh-label {
      font-size: 10.5px; font-weight: 600; letter-spacing: .12em;
      text-transform: uppercase; color: var(--muted); margin-bottom: 2px;
    }
    .khair-gold-hero .gh-row {
      display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
    }
    .khair-gold-hero .gh-value {
      font-size: 22px; font-weight: 800; letter-spacing: -.6px;
      color: var(--ink); font-variant-numeric: tabular-nums;
    }
    .khair-gold-hero .gh-sub { font-size: 12px; color: var(--muted); margin-top: 2px; }

    .khair-holding-card {
      background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 16px; box-shadow: var(--shadow-sm);
      animation: fadeUp .55s var(--ease) both;
      transition: transform .25s var(--ease), box-shadow .25s var(--ease), border-color .25s var(--ease);
      color: var(--ink); min-width: 0;
      position: relative; overflow: hidden;
    }
    .khair-holding-card:hover {
      transform: translateY(-2px); box-shadow: var(--shadow-md);
      border-color: color-mix(in srgb, var(--primary-bright) 30%, var(--border));
    }
    .khair-holding-card.gain {
      border-color: rgba(5,150,105,.35);
      background: linear-gradient(135deg, color-mix(in srgb, var(--success) 6%, var(--surface)) 0%, var(--surface) 100%);
    }
    .khair-holding-card.loss {
      border-color: rgba(220,38,38,.35);
      background: linear-gradient(135deg, color-mix(in srgb, var(--danger) 6%, var(--surface)) 0%, var(--surface) 100%);
    }
    .khair-holding-card .hc-head {
      display: flex; align-items: center; justify-content: space-between;
      gap: 8px; margin-bottom: 10px; flex-wrap: wrap;
    }
    .khair-holding-card .hc-name {
      font-size: 15px; font-weight: 700; color: var(--ink);
    }
    .khair-holding-card .hc-weight {
      font-size: 12px; font-weight: 600; color: var(--muted);
      background: var(--surface-2); padding: 2px 8px; border-radius: 999px;
    }
    .khair-holding-card .hc-value {
      font-size: 22px; font-weight: 800; letter-spacing: -.5px;
      color: var(--ink); font-variant-numeric: tabular-nums;
    }
    .khair-holding-card .hc-meta {
      display: flex; gap: 10px; flex-wrap: wrap;
      margin-top: 8px; font-size: 11.5px; color: var(--muted);
    }
    .khair-holding-card .hc-meta strong { color: var(--ink); }

    .khair-gold-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 14px; }
    .khair-gold-item {
      background: var(--surface-2); border-radius: 10px; padding: 12px;
      border: 1px solid transparent; transition: all .25s var(--ease);
    }
    .khair-gold-item:hover {
      transform: translateY(-2px) scale(1.01);
      border-color: rgba(244,63,94,.25);
      box-shadow: 0 4px 12px var(--glow);
    }
    .khair-gold-item .g-label { font-size: 10.5px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
    .khair-gold-item .g-value { font-size: 16px; font-weight: 700; margin-top: 4px; color: var(--ink); }
    .khair-gold-item .g-sub { font-size: 11px; color: var(--muted); margin-top: 2px; }

    .khair-month-grid-compact {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(62px, 1fr));
      gap: 6px;
      margin-top: 10px;
    }
    .khair-mb {
      position: relative;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 8px 4px 6px;
      overflow: hidden;
      animation: fadeUp .5s var(--ease) both;
      animation-delay: calc(var(--i, 0) * 40ms);
      transition: transform .3s var(--ease), box-shadow .3s var(--ease), border-color .3s var(--ease);
      text-align: center;
      min-width: 0;
    }
    .khair-mb:hover {
      transform: translateY(-2px) scale(1.03);
      box-shadow: var(--shadow-md);
      border-color: color-mix(in srgb, var(--primary-bright) 35%, var(--border));
    }
    .khair-mb.paid {
      background: linear-gradient(160deg,
        color-mix(in srgb, var(--success-soft) 70%, var(--surface)) 0%,
        var(--surface) 100%);
      border-color: rgba(5, 150, 105, .3);
    }
    .khair-mb.pending {
      background: linear-gradient(160deg,
        color-mix(in srgb, var(--danger-soft) 70%, var(--surface)) 0%,
        var(--surface) 100%);
      border-color: rgba(220, 38, 38, .25);
    }
    .khair-mb .mb-month {
      font-size: 9px; font-weight: 700; letter-spacing: .04em;
      text-transform: uppercase; color: var(--muted);
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
      margin-bottom: 4px;
    }
    .khair-mb .mb-status {
      font-size: 10px; font-weight: 700; letter-spacing: -.1px;
    }
    .khair-mb.paid .mb-status { color: var(--success); }
    .khair-mb.pending .mb-status { color: var(--danger); }
    .khair-mb .mb-dot {
      width: 5px; height: 5px; border-radius: 50%;
      margin: 3px auto 0;
    }
    .khair-mb.paid .mb-dot { background: var(--success); box-shadow: 0 0 5px var(--success); }
    .khair-mb.pending .mb-dot { background: var(--danger); box-shadow: 0 0 5px var(--danger); }
    .khair-mb .mb-bottom-bar {
      position: absolute; bottom: 0; left: 0; right: 0; height: 2.5px;
      background: var(--border); overflow: hidden;
    }
    .khair-mb .mb-bottom-bar > div {
      height: 100%;
      background: linear-gradient(90deg, var(--primary), var(--primary-bright), var(--primary));
      background-size: 200% 100%;
      animation: gradientShift 3s ease infinite;
    }
    .khair-mb.paid .mb-bottom-bar > div {
      background: linear-gradient(90deg, #059669, #10B981, #059669);
      background-size: 200% 100%;
    }
    .khair-mb.pending .mb-bottom-bar > div {
      background: linear-gradient(90deg, #DC2626, #EF4444, #DC2626);
      background-size: 200% 100%;
    }

    .khair-month-grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(100px, 1fr));
      gap: 8px;
      margin-top: 10px;
    }

    .khair-report-tile {
      background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 12px 14px; box-shadow: var(--shadow-sm);
      transition: all .3s var(--ease); color: var(--ink); position: relative; overflow: hidden;
      animation: fadeUp .5s var(--ease) both;
      animation-delay: calc(var(--i, 0) * 60ms);
      display: flex; align-items: center; gap: 10px;
    }
    .khair-report-tile:hover {
      transform: translateY(-2px); box-shadow: var(--shadow-lg);
      border-color: color-mix(in srgb, var(--primary-bright) 35%, var(--border));
    }
    .khair-report-tile .icon {
      font-size: 20px; transition: transform .3s var(--ease); flex-shrink: 0;
      width: 32px; height: 32px; border-radius: 9px;
      display: grid; place-items: center; background: var(--surface-2);
    }
    .khair-report-tile:hover .icon { transform: scale(1.1) rotate(-6deg); }
    .khair-report-tile .t-body { flex: 1; min-width: 0; }
    .khair-report-tile .t-title { font-size: 13.5px; font-weight: 650; color: var(--ink); }
    .khair-report-tile .t-desc {
      font-size: 11px; color: var(--muted); margin-top: 1px;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    }
    .khair-month-tile {
      background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 14px; cursor: pointer;
      transition: all .25s var(--ease); color: var(--ink);
      animation: fadeUp .45s var(--ease) both;
      animation-delay: calc(var(--i, 0) * 55ms);
      display: flex; align-items: center; justify-content: space-between; gap: 12px;
      flex-wrap: wrap;
    }
    .khair-month-tile:hover {
      transform: translateY(-2px); box-shadow: var(--shadow-md);
      border-color: color-mix(in srgb, var(--primary-bright) 35%, var(--border));
    }
    .khair-month-tile .mt-month { font-size: 14.5px; font-weight: 700; color: var(--ink); }
    .khair-month-tile .mt-metrics {
      display: flex; gap: 12px; flex-wrap: wrap; font-size: 12px; color: var(--muted);
    }
    .khair-month-tile .mt-metrics strong { color: var(--ink); }

    [data-testid="stDialog"] { z-index: 1000; }
    [data-testid="stDialog"]::before {
      content: ""; position: fixed; inset: 0;
      background: rgba(2, 8, 24, .78);
      backdrop-filter: blur(10px) saturate(140%);
      z-index: -1;
      animation: fadeIn .3s var(--ease) both;
    }
    body.khair-dark [data-testid="stDialog"]::before {
      background: rgba(0, 4, 14, .85);
    }
    [data-testid="stDialog"] > div {
      background: var(--surface) !important;
      border: 1px solid var(--border) !important;
      border-radius: 22px !important;
      box-shadow:
        0 24px 80px rgba(0, 0, 0, .6),
        0 0 0 1px rgba(255, 255, 255, .05) inset !important;
      animation: popIn .38s var(--ease) both;
      max-height: 90vh;
      overflow-y: auto;
    }
    [data-testid="stDialog"] button[kind="header"] {
      color: var(--muted) !important;
      transition: color .2s var(--ease);
    }
    [data-testid="stDialog"] button[kind="header"]:hover {
      color: var(--primary-bright) !important;
    }
    [data-testid="stDialog"] ~ div,
    [data-testid="stDialog"] ~ iframe { z-index: 999 !important; }
    body:has([data-testid="stDialog"]) [data-testid="stAppViewContainer"] {
      filter: brightness(.7) saturate(.85);
      transition: filter .3s var(--ease);
    }
    body:has([data-testid="stDialog"]) [data-testid="stAppViewContainer"]::after {
      opacity: 0;
    }

    .khair-member-tiles {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 10px;
      margin-bottom: 16px;
    }
    .khair-member-tiles .khair-kpi { padding: 14px; }
    .khair-member-tiles .khair-kpi .value { font-size: 22px; }
    .khair-member-tiles .khair-kpi .hint { font-size: 11px; }

    .khair-quick-tiles {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 10px;
      margin-bottom: 18px;
    }
    .khair-quick-head {
      display: flex; align-items: center; gap: 12px;
      margin-bottom: 14px;
      animation: popIn .4s var(--ease) both;
      flex-wrap: wrap;
    }
    .khair-quick-head .qh-name {
      font-size: 20px; font-weight: 800; letter-spacing: -.5px;
      color: var(--ink); min-width: 0;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    }
    .khair-quick-head .qh-status {
      font-size: 11px; color: var(--muted);
      padding: 3px 9px; border-radius: 999px;
      background: var(--surface-2); border: 1px solid var(--border);
      white-space: nowrap;
    }

    @media (max-width: 960px) {
      .khair-kpi-row { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 16px 0 14px; }
      .khair-quick-tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
      .khair-gold-hero-row { grid-template-columns: 1fr 1fr; }
      .khair-gold-row { grid-template-columns: 1fr 1fr; }
      .khair-gold-top { grid-template-columns: 1fr; }
      .khair-grid-2, .khair-grid-3 { grid-template-columns: 1fr; }
      .khair-hero { padding: 10px 14px; gap: 8px; }
      .khair-nav { width: 100%; margin-left: 0; order: 3; overflow-x: auto; flex-wrap: nowrap; padding-bottom: 2px; }
      .khair-nav::-webkit-scrollbar { display: none; }
      .khair-nav { scrollbar-width: none; }
      .khair-title { font-size: 22px; }
      .khair-kpi .value { font-size: 24px; }
      .khair-kpi { padding: 14px 14px 12px; }
      .khair-card { padding: 16px; }
      .khair-ring { width: 90px; height: 90px; }
      .khair-ring span { font-size: 18px; }
      .khair-mini-ring { width: 50px; height: 50px; }
      .khair-mini-ring span { font-size: 12px; }
      .khair-member-tiles { grid-template-columns: repeat(3, 1fr); gap: 8px; }
    }

    @media (max-width: 640px) {
      .block-container {
        padding-left: .5rem !important;
        padding-right: .5rem !important;
        max-width: 100% !important;
      }
      .khair-hero { padding: 8px 12px; gap: 8px; margin: 0 -.5rem 0; }
      .khair-ticker-wrap { margin: 0 -.5rem 16px; padding: 6px 0; }
      .khair-brand { font-size: 15px; }
      .khair-brand-mark { width: 28px; height: 28px; font-size: 12px; }
      .khair-brand .ar { font-size: 10px; }
      .khair-pill { display: none; }
      .khair-btn { font-size: 12px; padding: 6px 10px; }
      .khair-top-right { gap: 4px; }
      .khair-nav a { padding: 6px 9px; font-size: 12.5px; }
      .khair-title { font-size: 20px; }
      .khair-sub { font-size: 12px; }
      .khair-section-heading { font-size: 14px; margin: 14px 0 8px; }

      .khair-kpi-row {
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 10px; margin: 14px 0 12px;
      }
      .khair-quick-tiles {
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 8px;
      }
      .khair-gold-hero-row { grid-template-columns: 1fr; gap: 10px; }
      .khair-gold-row { grid-template-columns: 1fr; }
      .khair-gold-tile { padding: 16px; }
      .khair-gold-tile .gt-value { font-size: 24px; }
      .khair-gold-tile .gt-label { font-size: 10px; }
      .khair-kpi { padding: 12px 12px 10px; border-radius: 12px; }
      .khair-kpi .label { font-size: 9.5px; }
      .khair-kpi .ic { width: 22px; height: 22px; font-size: 11px; }
      .khair-kpi .value { font-size: 20px; letter-spacing: -.4px; }
      .khair-kpi .value .cur { font-size: 10px; }
      .khair-kpi .hint { font-size: 10.5px; margin-top: 4px; }

      .khair-member-tiles { grid-template-columns: 1fr; gap: 8px; }
      .khair-member-tiles .khair-kpi { padding: 12px; }
      .khair-member-tiles .khair-kpi .value { font-size: 20px; }

      .khair-quick-head { gap: 8px; margin-bottom: 10px; }
      .khair-quick-head .qh-name { font-size: 17px; max-width: 60vw; }
      .khair-quick-head .qh-status { font-size: 10px; padding: 2px 7px; }

      .khair-card { padding: 14px; border-radius: 12px; }
      .khair-card h3 { font-size: 13.5px; }

      .khair-grid-2, .khair-grid-3 { grid-template-columns: 1fr; gap: 10px; margin-bottom: 10px; }
      .khair-gold-top { grid-template-columns: 1fr; gap: 10px; }

      .khair-ring-wrap { gap: 12px; }
      .khair-ring { width: 80px; height: 80px; }
      .khair-ring span { font-size: 16px; }
      .khair-ring-info .big { font-size: 13.5px; }
      .khair-ring-info .small { font-size: 11px; }
      .khair-mini-progress { padding: 10px 12px; gap: 10px; }
      .khair-mini-ring { width: 46px; height: 46px; }
      .khair-mini-ring span { font-size: 11px; }
      .khair-mini-big { font-size: 13px; }
      .khair-mini-sub { font-size: 10px; }

      .khair-list-row {
        grid-template-columns: 24px 1fr auto;
        gap: 8px; padding: 8px 10px; font-size: 12.5px;
      }
      .khair-list-row .khair-badge:nth-last-of-type(1) { display: none; }
      .khair-list-row .khair-amount { font-size: 12px; }
      .khair-list-row .name { font-size: 12.5px; }
      .khair-list-row .months { font-size: 10.5px; }
      .khair-rank { width: 20px; height: 20px; font-size: 10px; }

      .khair-month-grid-compact {
        grid-template-columns: repeat(auto-fill, minmax(58px, 1fr));
        gap: 5px;
      }
      .khair-mb { padding: 6px 3px 5px; }
      .khair-mb .mb-month { font-size: 8.5px; }
      .khair-mb .mb-status { font-size: 9px; }

      .khair-month-grid {
        grid-template-columns: repeat(auto-fill, minmax(85px, 1fr));
        gap: 6px;
      }
      .khair-month-grid .khair-mb { padding: 8px 6px 6px; }
      .khair-month-grid .khair-mb .mb-month { font-size: 9px; }
      .khair-month-grid .khair-mb .mb-value { font-size: 15px; }
      .khair-month-grid .khair-mb .mb-label { font-size: 9.5px; }

      .khair-gold-hero { padding: 12px; min-height: 100px; }
      .khair-gold-hero .gh-value { font-size: 20px; }
      .khair-gold-hero .gh-row { gap: 8px; }
      .khair-pl-badge { padding: 4px 8px; font-size: 10.5px; }
      .khair-pl-badge .arrow { font-size: 12px; }

      .khair-holding-card { padding: 12px; }
      .khair-holding-card .hc-value { font-size: 18px; }
      .khair-holding-card .hc-name { font-size: 13.5px; }

      .khair-month-tile { padding: 12px; flex-direction: column; align-items: flex-start; gap: 8px; }
      .khair-month-tile .mt-metrics { gap: 8px; font-size: 11.5px; }
      .khair-month-tile .mt-month { font-size: 13.5px; }

      .khair-report-tile { padding: 10px 12px; }
      .khair-report-tile .icon { width: 28px; height: 28px; font-size: 18px; }
      .khair-report-tile .t-title { font-size: 12.5px; }
      .khair-report-tile .t-desc { font-size: 10.5px; }

      .stTabs [data-baseweb="tab-list"] { gap: 2px; padding: 2px 0; }
      .stTabs [data-baseweb="tab"] { padding: 5px 10px !important; font-size: 12px !important; }

      [data-testid="stDialog"] > div { border-radius: 16px !important; }
      [data-testid="stDialog"] > div > div { padding: 16px !important; }

      .khair-ticker-track { gap: 24px; animation-duration: 40s; }
      .khair-ticker-item { font-size: 11.5px; }
      .khair-ticker-item .tick-icon { font-size: 13px; }
      .khair-ticker-wrap::before, .khair-ticker-wrap::after { width: 20px; }

      [data-testid="stDialog"] div[style*="grid-template-columns:repeat(4,1fr)"] {
        grid-template-columns: repeat(2, 1fr) !important;
      }
    }

    @media (max-width: 380px) {
      .khair-kpi-row { grid-template-columns: 1fr; gap: 8px; }
      .khair-quick-tiles { grid-template-columns: 1fr; gap: 8px; }
      .khair-gold-hero-row { grid-template-columns: 1fr; }
      .khair-gold-row { grid-template-columns: 1fr; }
      .khair-member-tiles { grid-template-columns: 1fr; }
      .khair-kpi .value { font-size: 22px; }
      .khair-brand { font-size: 14px; }
      .khair-nav a { padding: 5px 8px; font-size: 12px; }
      .khair-list-row { grid-template-columns: 1fr auto; }
      .khair-list-row .khair-rank { display: none; }
      .khair-ticker-track { animation-duration: 32s; }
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
if "selected_member" not in st.session_state:
    st.session_state.selected_member = None
if "selected_month_popup" not in st.session_state:
    st.session_state.selected_month_popup = None
if "last_refresh_ts" not in st.session_state:
    st.session_state.last_refresh_ts = None
if "fetch_counter" not in st.session_state:
    st.session_state.fetch_counter = 0

qp = st.query_params
if "page" in qp and qp["page"] in {"dashboard", "members", "ledger", "gold", "reminders", "reports"}:
    st.session_state.page = qp["page"]

if "toggle_theme" in qp:
    st.session_state.theme = "dark" if st.session_state.theme == "light" else "light"
    current_page = qp.get("page", st.session_state.page)
    st.query_params.clear()
    st.query_params["page"] = current_page
    st.rerun()

if "view_member" in qp:
    st.session_state.selected_member = qp["view_member"]
    current_page = qp.get("page", st.session_state.page)
    st.query_params.clear()
    st.query_params["page"] = current_page
    st.rerun()

if "view_month" in qp:
    st.session_state.selected_month_popup = qp["view_month"]
    current_page = qp.get("page", st.session_state.page)
    st.query_params.clear()
    st.query_params["page"] = current_page
    st.rerun()

if "refresh" in qp:
    fetch_sheet.clear()
    fetch_gold.clear()
    st.cache_data.clear()
    st.session_state.pop("sheet_data", None)
    st.session_state.pop("gold_data", None)
    st.session_state.fetch_counter += 1
    st.session_state.last_refresh_ts = datetime.now().astimezone()
    current_page = qp.get("page", st.session_state.page)
    st.query_params.clear()
    st.query_params["page"] = current_page
    st.rerun()

inject_css()

is_dark = st.session_state.theme == "dark"
if is_dark:
    st.html('<style>body, html, .stApp, [data-testid="stAppViewContainer"] { background:#060D1F !important; color:#E4ECF7 !important; }</style>')
st.html(f"""
<script>
  const isDark = {str(is_dark).lower()};
  const apply = () => {{
    if (isDark) document.body.classList.add("khair-dark");
    else document.body.classList.remove("khair-dark");
  }};
  apply();
  setTimeout(apply, 100);
  setTimeout(apply, 500);
</script>
""")

if "sheet_data" not in st.session_state:
    try:
        st.session_state.sheet_data = fetch_sheet()
        st.session_state.sheet_error = None
        st.session_state.last_refresh_ts = st.session_state.sheet_data.get("loaded_at")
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
        <a class="khair-btn" href="?page={current}&refresh=1">↻ Refresh</a>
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
if "Status" not in members.columns:
    members["Status"] = "Active"
members["Status"] = members["Status"].fillna("Active").replace("", "Active")
data["members"] = members

months = data["months"]
fee = data["monthly_fee"]
selected_month = months[-1]
month_pos = months.index(selected_month)
months_to_date = months[: month_pos + 1]

active_members = members[members["Status"] == "Active"]
active_total = len(active_members)
total = len(members)
paid = int((active_members[selected_month] > 0).sum())
due_count = active_total - paid
due_amount = due_count * fee
total_collected = float(members[months].sum().sum())
month_collected = float(members[selected_month].sum())
completion = paid / active_total if active_total else 0
unpaid_counts = members[months_to_date].le(0).sum(axis=1)

positions = gold_positions(gold, data["gold_purchase_values"]) if gold else []
gold_pnl = sum(p["P/L"] for p in positions)
gold_cost = sum(p["Cost"] for p in positions)
gold_value = sum(p["Value"] for p in positions)
gold_pct = gold_pnl / gold_cost * 100 if gold_cost else 0

gold_weight_total = sum(p["Weight"] for p in positions) if positions else 0
if positions:
    total_weight = sum(p["Weight"] for p in positions)
    avg_live = sum(p["Rate"] * p["Weight"] for p in positions) / total_weight if total_weight else 0
    avg_buy = sum(p["Purchase rate"] * p["Weight"] for p in positions) / total_weight if total_weight else 0
    spread = avg_live - avg_buy
else:
    avg_live = avg_buy = spread = 0

gold_pnl_per_member = gold_pnl / total if total else 0
gold_share_cost = gold_cost / total if total else 0
gold_share_value = gold_value / total if total else 0

pending = []
for idx, row in members.iterrows():
    if row["Status"] != "Active":
        continue
    um = [m for m in months_to_date if float(row[m]) <= 0]
    if um:
        pending.append({
            "Name": row["Name"], "Unpaid months": len(um),
            "Months": um, "Amount due": len(um) * fee,
        })
pending.sort(key=lambda d: (-d["Unpaid months"], d["Name"].lower()))

# ═══════════════════════════════════════════════════════════════
# MONTH-BY-MONTH — COMPACT
# ═══════════════════════════════════════════════════════════════
def render_month_grid_compact(row, months_list):
    cells = ""
    for i, mm in enumerate(months_list):
        amt = float(row[mm]) if mm in row else 0.0
        is_paid = amt > 0
        cls = "paid" if is_paid else "pending"
        status_str = "Paid" if is_paid else "Pending"
        bar_width = "100%" if is_paid else "40%"
        cells += f"""
        <div class="khair-mb {cls}" style="--i:{i}">
          <div class="mb-month">{month_label(mm)}</div>
          <div class="mb-status">{status_str}</div>
          <div class="mb-dot"></div>
          <div class="mb-bottom-bar"><div style="width:{bar_width}"></div></div>
        </div>
        """
    return f'<div class="khair-month-grid-compact">{cells}</div>'


def render_month_grid(row, months_list):
    cells = ""
    for i, mm in enumerate(months_list):
        amt = float(row[mm]) if mm in row else 0.0
        is_paid = amt > 0
        cls = "paid" if is_paid else "pending"
        value_str = f"BHD {amt:,.0f}" if is_paid else "—"
        label_str = "Paid" if is_paid else "Pending"
        bar_width = "100%" if is_paid else "40%"
        cells += f"""
        <div class="khair-mb {cls}" style="--i:{i}">
          <div class="mb-month">{month_label(mm)}</div>
          <div class="mb-value">{value_str}</div>
          <div class="mb-label">{label_str}</div>
          <div class="mb-bottom-bar"><div style="width:{bar_width}"></div></div>
        </div>
        """
    return f'<div class="khair-month-grid">{cells}</div>'


# ═══════════════════════════════════════════════════════════════
# TICKER
# ═══════════════════════════════════════════════════════════════
def render_ticker():
    iban_short = data.get("iban_no", "")
    ticks = [
        ("💰", "Collected", f"BHD {total_collected:,.2f}", ""),
        ("📅", month_label(selected_month), f"BHD {month_collected:,.2f}", ""),
        ("✅", "Paid", f"{paid} / {active_total}", ""),
        ("⏳", "Pending", f"{due_count} · BHD {due_amount:,.0f}", "neg" if due_amount > 0 else ""),
        ("◈", "Gold", f"BHD {gold_value:,.2f}", ""),
        ("◆", "Gold P/L", f"{'+' if gold_pnl >= 0 else '−'}BHD {abs(gold_pnl):,.2f}", "pos" if gold_pnl >= 0 else "neg"),
        ("⚖", "Gold weight", f"{gold_weight_total:g} g", ""),
        ("⇅", "Spread /g", f"{'+' if spread >= 0 else '−'}BHD {abs(spread):,.2f}", "pos" if spread >= 0 else "neg"),
        ("💼", "Active members", f"{active_total}", ""),
        ("👥", "Total members", f"{total}", ""),
        ("💳", "IBAN", iban_short or "Not listed", ""),
        ("📈", "Collected %", f"{round(completion * 100)}%", ""),
    ]
    items_html = ""
    for emoji, label, value, cls in ticks:
        items_html += f"""
        <span class="khair-ticker-item">
          <span class="tick-icon">{emoji}</span>
          <span class="tick-label">{label}</span>
          <span class="tick-val {cls}">{value}</span>
        </span>
        <span class="khair-ticker-sep">│</span>
        """
    track = f'<div class="khair-ticker-track">{items_html}{items_html}</div>'
    st.html(f'<div class="khair-ticker-wrap" aria-label="Live fund ticker">{track}</div>')


# ═══════════════════════════════════════════════════════════════
# POPUPS
# ═══════════════════════════════════════════════════════════════
@st.dialog("Member details", width="large")
def show_member_popup(name):
    row = members.loc[members["Name"] == name].iloc[0]
    is_active = row["Status"] == "Active"
    dot_cls = "active" if is_active else "inactive"
    paid_n = int(sum(row[mm] > 0 for mm in months_to_date))
    unpaid_n = len(months_to_date) - paid_n
    total_paid = float(members.loc[members["Name"] == name, months].sum().sum())

    actual_fund_value = total_paid + gold_pnl_per_member
    is_gain = gold_pnl_per_member >= 0
    gold_badge_cls = "gain" if is_gain else "loss"
    gold_arrow = "▲" if is_gain else "▼"

    st.html(f"""
    <div style="display:flex;align-items:center;gap:12px;margin-bottom:20px;
                animation: popIn .4s var(--ease) both;flex-wrap:wrap">
      <span class="khair-dot {dot_cls}" style="width:12px;height:12px"></span>
      <div style="font-size:22px;font-weight:800;letter-spacing:-.5px;color:var(--ink)">{name}</div>
      <span style="font-size:11px;color:var(--muted);margin-left:auto;
                   padding:3px 9px;border-radius:999px;
                   background:var(--surface-2);border:1px solid var(--border)">
        {"Active" if is_active else "Inactive"}
      </span>
    </div>
    """)

    st.html(f"""
    <div class="khair-member-tiles">
      <div class="khair-kpi success" style="--i:0">
        <div class="head"><div class="label">Paid</div><div class="ic">✓</div></div>
        <div class="value"><span class="cur">BHD</span><span>{total_paid:,.2f}</span></div>
        <div class="hint">{paid_n} of {len(months_to_date)} months paid</div>
      </div>
      <div class="khair-kpi warn" style="--i:1">
        <div class="head"><div class="label">Due</div><div class="ic">◆</div></div>
        <div class="value"><span class="cur">BHD</span><span>{unpaid_n * fee:,.2f}</span></div>
        <div class="hint">{unpaid_n} month(s) pending</div>
      </div>
      <div class="khair-kpi primary" style="--i:2">
        <div class="head"><div class="label">Actual fund value</div><div class="ic">◈</div></div>
        <div class="value"><span class="cur">BHD</span><span>{actual_fund_value:,.2f}</span></div>
        <div class="hint">
          Paid <strong>BHD {total_paid:,.2f}</strong>
          <span style="color:{'var(--success)' if is_gain else 'var(--danger)'};font-weight:700">
            {gold_pnl_per_member:+,.2f}
          </span> gold P/L
        </div>
      </div>
    </div>
    """)

    st.html(f"""
    <div class="khair-card" style="padding:14px;margin-bottom:16px;display:flex;align-items:center;gap:12px;flex-wrap:wrap">
      <span class="khair-pl-badge {gold_badge_cls}">
        <span class="arrow">{gold_arrow}</span>
        {"PROFIT" if is_gain else "LOSS"}
      </span>
      <div style="flex:1;min-width:200px">
        <div style="font-size:12px;color:var(--muted);letter-spacing:.06em;text-transform:uppercase;font-weight:600">Gold holding (equal share)</div>
        <div style="font-size:13px;color:var(--ink);margin-top:4px">
          Cost <strong>BHD {gold_share_cost:,.2f}</strong> ·
          Value <strong>BHD {gold_share_value:,.2f}</strong> ·
          P/L <strong style="color:{'var(--success)' if is_gain else 'var(--danger)'}">{gold_pnl_per_member:+,.2f}</strong>
        </div>
      </div>
    </div>
    """)

    st.html('<div class="khair-section-heading">Month-by-month</div>')
    st.html(render_month_grid_compact(row, months))


@st.dialog("Month summary", width="large")
def show_month_popup(month):
    mtd = months[: months.index(month) + 1]
    collected = float(members[month].sum())
    paid_count = int((members[month] > 0).sum())
    pending_count = total - paid_count
    expected = total * fee
    pct = paid_count / total * 100 if total else 0
    month_pending = []
    for _, r in members.iterrows():
        if float(r[month]) <= 0:
            month_pending.append({"Name": r["Name"], "Status": r["Status"]})
    month_pending.sort(key=lambda d: d["Name"].lower())

    st.html(f"""
    <div style="display:flex;align-items:center;gap:12px;margin-bottom:20px;
                animation: popIn .4s var(--ease) both;flex-wrap:wrap">
      <div style="font-size:22px;font-weight:800;letter-spacing:-.5px;color:var(--ink)">
        {month_label(month)}
      </div>
      <span class="khair-badge {'ok' if collected >= expected else 'warn'}"
            style="margin-left:auto">
        {pct:.0f}% collected
      </span>
    </div>
    """)

    st.html(f"""
    <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:18px">
      <div class="khair-kpi primary" style="--i:0;padding:14px">
        <div class="head"><div class="label">Collected</div><div class="ic">✦</div></div>
        <div class="value" style="font-size:22px"><span class="cur">BHD</span><span>{collected:,.0f}</span></div>
        <div class="hint">{pct:.0f}% of target</div>
      </div>
      <div class="khair-kpi success" style="--i:1;padding:14px">
        <div class="head"><div class="label">Paid</div><div class="ic">✓</div></div>
        <div class="value" style="font-size:22px"><span>{paid_count}</span></div>
        <div class="hint">of {total}</div>
      </div>
      <div class="khair-kpi danger" style="--i:2;padding:14px">
        <div class="head"><div class="label">Pending</div><div class="ic">!</div></div>
        <div class="value" style="font-size:22px"><span>{pending_count}</span></div>
        <div class="hint">not yet paid</div>
      </div>
      <div class="khair-kpi warn" style="--i:3;padding:14px">
        <div class="head"><div class="label">Target</div><div class="ic">◎</div></div>
        <div class="value" style="font-size:22px"><span class="cur">BHD</span><span>{expected:,.0f}</span></div>
        <div class="hint">{total} × {fee:.0f}</div>
      </div>
    </div>
    """)

    st.html('<div class="khair-section-heading">Progress</div>')
    st.html(f"""
    <div class="khair-card" style="padding:16px;animation: fadeUp .45s var(--ease) both">
      <div class="khair-ring-wrap">
        <div class="khair-ring" style="--p:{round(pct)}%"><span>{round(pct)}%</span></div>
        <div class="khair-ring-info">
          <div class="big">{paid_count} of {total} paid</div>
          <div class="small">BHD {collected:,.2f} of BHD {expected:,.0f}</div>
          <div class="khair-bar"><div style="width:{round(pct)}%"></div></div>
        </div>
      </div>
    </div>
    """)

    st.html('<div class="khair-section-heading">Pending members</div>')
    if month_pending:
        for i, d in enumerate(month_pending[:15]):
            dot_cls = "active" if d["Status"] == "Active" else "inactive"
            st.html(f"""
            <div class="khair-list-row" style="--i:{i};grid-template-columns:1fr auto;">
              <div class="name"><span class="khair-dot {dot_cls}" style="margin-right:6px"></span>{d['Name']}</div>
              <span class="khair-amount" style="color:var(--danger)">BHD {fee:,.0f}</span>
            </div>
            """)
    else:
        st.success(f"Everyone is paid in {month_label(month)} 🎉")


if st.session_state.selected_member:
    popup_name = st.session_state.selected_member
    st.session_state.selected_member = None
    if popup_name in members["Name"].values:
        show_member_popup(popup_name)

if st.session_state.selected_month_popup:
    popup_month = st.session_state.selected_month_popup
    st.session_state.selected_month_popup = None
    if popup_month in months:
        show_month_popup(popup_month)


page = st.session_state.page

# ═══════════════════════════════════════════════════════════════
# DASHBOARD
# ═══════════════════════════════════════════════════════════════
if page == "dashboard":
    render_ticker()
    last_ts = st.session_state.last_refresh_ts or data.get("loaded_at")
    formatted = last_ts.strftime("%d %b %Y · %H:%M") if last_ts else "unknown"

    st.html(f"""
    <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:8px">
      <div>
        <div class="khair-eyebrow">Group Fund · {month_label(selected_month)}</div>
        <h1 class="khair-title">Dashboard</h1>
      </div>
      <div class="khair-stamp" title="Last update timestamp">
        <span class="dot"></span>
        <span>Last update</span>
        <strong class="date">{formatted}</strong>
      </div>
    </div>
    """)

    inactive_count = total - active_total
    st.html(f"""
    <div style="display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;margin:20px 0 16px"
         class="khair-kpi-row-dash">
      <div class="khair-kpi primary" style="--i:0">
        <div class="head"><div class="label">Total collected</div><div class="ic">✦</div></div>
        <div class="value"><span class="cur">BHD</span><span>{total_collected:,.2f}</span></div>
        <div class="hint">{active_total} active · {inactive_count} inactive</div>
      </div>
      <div class="khair-kpi" style="--i:1">
        <div class="head"><div class="label">This month</div><div class="ic">◷</div></div>
        <div class="value"><span class="cur">BHD</span><span>{month_collected:,.2f}</span></div>
        <div class="hint">{paid} of {active_total} paid</div>
      </div>
      <div class="khair-kpi danger" style="--i:2">
        <div class="head"><div class="label">Outstanding</div><div class="ic">!</div></div>
        <div class="value"><span class="cur">BHD</span><span>{due_amount:,.2f}</span></div>
        <div class="hint">{due_count} pending</div>
      </div>
      <div class="khair-kpi warn" style="--i:3">
        <div class="head"><div class="label">Gold P/L</div><div class="ic">◆</div></div>
        <div class="value"><span class="cur">{"+BHD" if gold_pnl >= 0 else "-BHD"}</span><span>{abs(gold_pnl):,.2f}</span></div>
        <div class="hint">{gold_pct:+.1f}%</div>
      </div>
      <div class="khair-mini-progress" style="--i:4">
        <div class="khair-mini-ring" style="--p:{round(completion * 100)}%">
          <span>{round(completion * 100)}%</span>
        </div>
        <div class="khair-mini-info">
          <div class="khair-mini-label">Monthly progress</div>
          <div class="khair-mini-big">{paid} of {active_total} paid</div>
          <div class="khair-mini-sub">{due_count} pending · BHD {due_amount:,.0f}</div>
          <div class="khair-mini-bar"><div style="width:{round(completion * 100)}%"></div></div>
        </div>
      </div>
    </div>
    """)

    st.html('<div class="khair-section-heading">Collection trend</div>')
    chart_df = data["monthly"].melt(
        id_vars=["Month"],
        value_vars=["Collected (BHD)", "Expected (BHD)"],
        var_name="Series", value_name="BHD",
    )
    if is_dark:
        axis_color = "#7B92B5"
        title_color = "#7B92B5"
        grid_color = "rgba(100,140,220,.08)"
        domain_color = "#1A2B4D"
        label_color = "#B0BED4"
    else:
        axis_color = "#5A6480"
        title_color = "#5A6480"
        grid_color = "rgba(15,20,25,.06)"
        domain_color = "#BFCAD8"
        label_color = "#4A5568"

    trend_chart = (
        alt.Chart(chart_df)
        .mark_line(point=alt.OverlayMarkDef(size=55, filled=True), strokeWidth=2.5)
        .encode(
            x=alt.X("Month:N", title=None, sort=months, axis=alt.Axis(labelAngle=0)),
            y=alt.Y("BHD:Q", title="BHD", scale=alt.Scale(zero=True)),
            color=alt.Color(
                "Series:N",
                scale=alt.Scale(domain=["Collected (BHD)", "Expected (BHD)"],
                                range=["#F43F5E", "#FBBF24"]),
                legend=alt.Legend(orient="top", title=None,
                                  labelColor=axis_color, titleColor=axis_color),
            ),
            tooltip=["Month:N", "Series:N", alt.Tooltip("BHD:Q", format=",.2f")],
        )
        .properties(height=240, background="transparent")
        .configure_view(stroke=None)
        .configure_axis(
            gridColor=grid_color,
            labelColor=label_color,
            titleColor=title_color,
            domainColor=domain_color,
            tickColor=domain_color,
            labelFont="sans-serif",
            titleFont="sans-serif",
        )
    )
    st.altair_chart(trend_chart, width="stretch", key="chart_trend")

    st.html('<div class="khair-grid-2">')
    with st.container():
        if pending:
            for i, d in enumerate(pending[:8]):
                month_str = " · ".join(m.split("-")[0] for m in d["Months"])
                badge_cls = "danger" if d["Unpaid months"] >= 3 else "warn"
                st.html(f"""
                <a class="khair-list-row {'top' if i < 2 else ''}" href="?page={page}&view_member={quote(d['Name'])}" style="--i:{i};text-decoration:none">
                  <div class="khair-rank">{i + 1}</div>
                  <div>
                    <div class="name">{d['Name']}</div>
                    <div class="months">{month_str}</div>
                  </div>
                  <span class="khair-badge {badge_cls}">{d['Unpaid months']} mo</span>
                  <span class="khair-amount">BHD {d['Amount due']:.0f}</span>
                </a>
                """)
        else:
            st.success(f"Everyone is paid through {month_label(selected_month)}. 🎉")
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
            <div style="display:flex;justify-content:space-between;align-items:baseline;padding-top:10px;border-top:1px solid var(--border)">
              <span style="font-size:11px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)">Total value</span>
              <div>
                <span style="font-size:12px;font-weight:700;color:{'var(--success)' if gold_pnl>=0 else 'var(--danger)'};margin-right:8px">
                  {"+BHD" if gold_pnl >= 0 else "-BHD"} {abs(gold_pnl):,.2f}
                </span>
                <span style="font-size:16px;font-weight:700;color:var(--ink)">BHD {gold_value:,.2f}</span>
              </div>
            </div>
            """
        else:
            gold_html = '<div class="khair-sub">Add Gold 22k / Gold 24k values to the sheet.</div>'
        st.html(f"""
        <div class="khair-card">
          <h3>Gold portfolio</h3>
          <div class="sub">Live Bahrain rates</div>
          {gold_html}
        </div>
        """)
    st.html('</div>')

    st.html("""
    <style>
      @media (max-width: 1200px) {
        .khair-kpi-row-dash { grid-template-columns: repeat(4, minmax(0, 1fr)) !important; }
      }
      @media (max-width: 960px) {
        .khair-kpi-row-dash { grid-template-columns: repeat(3, minmax(0, 1fr)) !important; }
      }
      @media (max-width: 640px) {
        .khair-kpi-row-dash { grid-template-columns: repeat(2, minmax(0, 1fr)) !important; }
      }
      @media (max-width: 380px) {
        .khair-kpi-row-dash { grid-template-columns: 1fr !important; }
      }
    </style>
    """)

# ═══════════════════════════════════════════════════════════════
# MEMBERS
# ═══════════════════════════════════════════════════════════════
elif page == "members":
    st.html(f"""
    <div class="khair-eyebrow">Members · {month_label(selected_month)}</div>
    <h1 class="khair-title">Members</h1>
    <p class="khair-sub">Tap any member for details.</p>
    """)

    c1, c2 = st.columns([1.4, 1])
    with c1:
        search = st.text_input("Search", key="mem_search", placeholder="Search by name…",
                               label_visibility="collapsed")
    with c2:
        sel_month = st.selectbox("Month", months, index=len(months) - 1,
                                 format_func=month_label, key="mem_month",
                                 label_visibility="collapsed")

    c3, c4 = st.columns(2)
    with c3:
        status_filter = st.segmented_control(
            "Status", ["Everyone", "Active", "Inactive"],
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

    for i, (_, r) in enumerate(view.iterrows()):
        dot_cls = "active" if r["Status"] == "Active" else "inactive"
        st.html(f"""
        <a class="khair-list-row" href="?page={page}&view_member={quote(r['Name'])}"
           style="--i:{i};text-decoration:none;grid-template-columns:1fr auto auto auto;">
          <div class="name"><span class="khair-dot {dot_cls}" style="margin-right:6px"></span>{r['Name']}</div>
          <span class="khair-amount">BHD {r['Contributed']:,.0f}</span>
          <span class="khair-badge {'warn' if r['Unpaid'] > 0 else 'ok'}">{int(r['Unpaid'])}</span>
          <span class="khair-amount" style="color:var(--danger)">BHD {r['Outstanding']:,.0f}</span>
        </a>
        """)

    if view.empty:
        st.info("No members match the filters.")

    st.download_button(
        "📥 Download CSV",
        data=view.to_csv(index=False).encode("utf-8-sig"),
        file_name=f"khair-members-{sel_month.lower()}.csv",
        mime="text/csv",
    )

# ═══════════════════════════════════════════════════════════════
# LEDGER
# ═══════════════════════════════════════════════════════════════
elif page == "ledger":
    st.html(f"""
    <div class="khair-eyebrow">Ledger · {month_label(selected_month)}</div>
    <h1 class="khair-title">Fund ledger</h1>
    <p class="khair-sub">Values from the source sheet.</p>
    """)
    ledger = data["ledger"]

    st.html(f"""
    <section class="khair-kpi-row">
      <div class="khair-kpi primary" style="--i:0">
        <div class="head"><div class="label">Balance</div><div class="ic">◇</div></div>
        <div class="value"><span class="cur">BHD</span><span>{ledger.get("balance", 0) or 0:,.2f}</span></div>
        <div class="hint">From ledger</div>
      </div>
      <div class="khair-kpi" style="--i:1">
        <div class="head"><div class="label">Collection</div><div class="ic">✦</div></div>
        <div class="value"><span class="cur">BHD</span><span>{ledger.get("total collection", 0) or 0:,.2f}</span></div>
        <div class="hint">All months</div>
      </div>
      <div class="khair-kpi danger" style="--i:2">
        <div class="head"><div class="label">Outstanding</div><div class="ic">!</div></div>
        <div class="value"><span class="cur">BHD</span><span>{ledger.get("total outstanding", 0) or 0:,.2f}</span></div>
        <div class="hint">Pending</div>
      </div>
      <div class="khair-kpi warn" style="--i:3">
        <div class="head"><div class="label">Gold</div><div class="ic">◆</div></div>
        <div class="value"><span class="cur">BHD</span><span>{ledger.get("gold", 0) or 0:,.2f}</span></div>
        <div class="hint">From ledger</div>
      </div>
    </section>
    """)

    st.html('<div class="khair-section-heading">Ledger Breakdown</div>')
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
          <div class="hint">From ledger</div>
        </div>
        """
    st.html(f'<section class="khair-kpi-row">{tiles}</section>')

    st.html('<div class="khair-section-heading">Monthly Totals</div>')
    mv = data["monthly"].copy()
    mv = mv.iloc[::-1].reset_index(drop=True)
    for i, r in mv.iterrows():
        m_key = r["Month"]
        collected_m = float(r["Collected (BHD)"])
        paid_m = int(r["Paid members"])
        expected_m = float(r["Expected (BHD)"])
        pct = paid_m / total * 100 if total else 0
        st.html(f"""
        <a class="khair-month-tile" href="?page={page}&view_month={quote(m_key)}"
           style="--i:{i};text-decoration:none">
          <div>
            <div class="mt-month">{month_label(m_key)}</div>
            <div style="font-size:11.5px;color:var(--muted);margin-top:2px">
              {paid_m} of {total} · {pct:.0f}%
            </div>
          </div>
          <div class="mt-metrics">
            <div>BHD <strong>{collected_m:,.2f}</strong></div>
            <div style="color:{'var(--success)' if collected_m >= expected_m else 'var(--danger)'};font-weight:700">
              {"✓" if collected_m >= expected_m else "●"}
            </div>
          </div>
        </a>
        """)

# ═══════════════════════════════════════════════════════════════
# GOLD — swapped: hero row first, KPIs below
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
        total_cost = sum(p["Cost"] for p in positions)
        total_pct = total_pnl / total_cost * 100 if total_cost else 0
        per_member_pnl = total_pnl / total if total else 0
        is_gain = total_pnl >= 0
        hero_cls = "gain" if is_gain else "loss"
        arrow = "▲" if is_gain else "▼"

        # ── Row 1: Premium hero tiles (Total P/L · 22K · 24K) ──
        tiles_html = f"""
        <div class="khair-gold-tile {hero_cls}">
          <div class="gt-head">
            <div class="gt-label">Total P/L</div>
            <span class="khair-pl-icon {hero_cls}">
              <span class="arrow">{arrow}</span>
              {"PROFIT" if is_gain else "LOSS"}
            </span>
          </div>
          <div class="gt-value">
            <span class="cur">{"+BHD" if is_gain else "-BHD"}</span>
            <span>{abs(total_pnl):,.2f}</span>
          </div>
          <div class="gt-hint">
            <strong>{total_pct:+.2f}%</strong> vs cost · current value <strong>BHD {total_val:,.2f}</strong>
          </div>
        </div>
        """
        for p in positions:
            p_gain = p["P/L"] >= 0
            p_cls = "gain" if p_gain else "loss"
            p_arrow = "▲" if p_gain else "▼"
            tiles_html += f"""
            <div class="khair-gold-tile {p_cls}">
              <div class="gt-head">
                <div class="gt-label">{p['Holding']} · {p['Weight']:g} g</div>
                <span class="khair-pl-icon {p_cls}">
                  <span class="arrow">{p_arrow}</span>
                  {p['P/L']:+,.2f}
                </span>
              </div>
              <div class="gt-value">
                <span class="cur">BHD</span>
                <span>{p['Value']:,.2f}</span>
              </div>
              <div class="gt-hint">
                Live <strong>{p['Rate']:.2f}/g</strong> · Buy <strong>{p['Purchase rate']:.2f}/g</strong> · Cost <strong>BHD {p['Cost']:,.2f}</strong>
              </div>
            </div>
            """
        st.html(f'<div class="khair-gold-hero-row">{tiles_html}</div>')

        # ── Row 2: KPI tiles (Amount & weight bought · Current value · P/L per member · P/L %) ──
        st.html(f"""
        <section class="khair-kpi-row">
          <div class="khair-kpi primary" style="--i:0">
            <div class="head"><div class="label">Amount &amp; weight bought</div><div class="ic">◉</div></div>
            <div class="value"><span class="cur">BHD</span><span>{total_cost:,.2f}</span></div>
            <div class="hint">{gold_weight_total:g} g total weight</div>
          </div>
          <div class="khair-kpi" style="--i:1">
            <div class="head"><div class="label">Current value</div><div class="ic">◆</div></div>
            <div class="value"><span class="cur">BHD</span><span>{total_val:,.2f}</span></div>
            <div class="hint">Live rate</div>
          </div>
          <div class="khair-kpi {'success' if per_member_pnl >= 0 else 'danger'}" style="--i:2">
            <div class="head"><div class="label">P/L per member</div><div class="ic">◈</div></div>
            <div class="value"><span class="cur">{"+BHD" if per_member_pnl >= 0 else "-BHD"}</span><span>{abs(per_member_pnl):,.2f}</span></div>
            <div class="hint">{total} members</div>
          </div>
          <div class="khair-kpi warn" style="--i:3">
            <div class="head"><div class="label">P/L %</div><div class="ic">◷</div></div>
            <div class="value"><span>{total_pct:+.2f}%</span></div>
            <div class="hint">vs cost</div>
          </div>
        </section>
        """)

        st.html('<div class="khair-section-heading">5-Year Gold Price Trend</div>')
        current_22k = gold["22K"] if gold else 0
        hist = fetch_gold_history(current_22k)
        if is_dark:
            label_color = "#B0BED4"
            title_color = "#7B92B5"
            grid_color = "rgba(100,140,220,.08)"
            domain_color = "#1A2B4D"
        else:
            label_color = "#4A5568"
            title_color = "#5A6480"
            grid_color = "rgba(15,20,25,.06)"
            domain_color = "#BFCAD8"
        hist_chart = (
            alt.Chart(hist)
            .mark_area(
                line={"color": "#F43F5E", "strokeWidth": 2.5},
                color=alt.Gradient(
                    gradient="linear",
                    stops=[
                        alt.GradientStop(color="#F43F5E", offset=0),
                        alt.GradientStop(color="rgba(244,63,94,0.05)", offset=1),
                    ],
                    x1=1, x2=1, y1=1, y2=0,
                ),
                interpolate="monotone",
            )
            .encode(
                x=alt.X("Date:T", title=None, axis=alt.Axis(format="%b %Y", labelAngle=-30)),
                y=alt.Y("Price:Q", title="BHD / gram (22K)", scale=alt.Scale(zero=False)),
                tooltip=[alt.Tooltip("Date:T", title="Date", format="%b %Y"),
                         alt.Tooltip("Price:Q", title="Price/g", format=",.2f")],
            )
            .properties(height=240, background="transparent")
            .configure_view(stroke=None)
            .configure_axis(
                gridColor=grid_color,
                labelColor=label_color,
                titleColor=title_color,
                domainColor=domain_color,
                tickColor=domain_color,
                labelFont="sans-serif",
                titleFont="sans-serif",
            )
        )
        st.altair_chart(hist_chart, width="stretch")
        st.caption("Approximate 5-year trend anchored to current live rate")

# ═══════════════════════════════════════════════════════════════
# REMINDERS
# ═══════════════════════════════════════════════════════════════
elif page == "reminders":
    st.html(f"""
    <div class="khair-eyebrow">Reminders · {month_label(selected_month)}</div>
    <h1 class="khair-title">Reminders</h1>
    <p class="khair-sub">Choose a channel, preview, and share.</p>
    """)
    iban = data.get("iban_no", "")
    tab_group, tab_personal, tab_email = st.tabs(
        ["📣 Group", "💬 Personal", "✉️ Email"]
    )

    with tab_group:
        lines = [
            f"🌿 *KHAIR GROUP FUND | {month_label(selected_month)}*",
            "Hi, Good Day!",
            "",
            "📊 *FUND SUMMARY*",
            f"💰 Total contributions: BHD {total_collected:,.2f}",
            f"📅 This month: BHD {month_collected:,.2f} ({paid}/{active_total} active)",
            f"⏳ Current month outstanding: {due_count} members, BHD {due_amount:,.2f}",
            f"💳 *IBAN No: {iban or 'Not listed'}*",
        ]
        if pending:
            lines.append("\n⏳ *PENDING THROUGH THIS MONTH*\n👥 " +
                         ", ".join(f"{d['Name']} ({d['Unpaid months']} mo)" for d in pending[:20]))
        lines += ["", "Thanks and Regards,", "Khair Group Fund"]
        msg = "\n".join(lines)
        msg_edit = st.text_area("Message", value=msg, height=240, key="group_msg",
                                label_visibility="collapsed")
        st.link_button("📣 Open WhatsApp", f"https://wa.me/?text={quote(msg_edit)}", type="primary")

    with tab_personal:
        if not pending:
            st.success(f"Everyone is paid through {month_label(selected_month)}.")
        else:
            pick = st.selectbox("Pending member", [d["Name"] for d in pending], key="rem_pick")
            row = members.loc[members["Name"] == pick].iloc[0]
            um = [m for m in months_to_date if float(row[m]) <= 0]
            due = len(um) * fee
            paid_n = int(sum(row[mm] > 0 for mm in months_to_date))
            unpaid_n = len(months_to_date) - paid_n
            total_paid = float(members.loc[members["Name"] == pick, months].sum().sum())
            is_active = row["Status"] == "Active"
            dot_cls = "active" if is_active else "inactive"

            st.html('<div class="khair-section-heading">Quick view</div>')
            st.html(f"""
            <div class="khair-quick-head">
              <span class="khair-dot {dot_cls}" style="width:12px;height:12px"></span>
              <div class="qh-name">{pick}</div>
              <span class="qh-status">
                {"Active" if is_active else "Inactive"}
              </span>
            </div>
            """)
            st.html(f"""
            <div class="khair-quick-tiles">
              <div class="khair-kpi success" style="--i:0;padding:14px">
                <div class="head"><div class="label">Paid months</div><div class="ic">✓</div></div>
                <div class="value" style="font-size:22px"><span>{paid_n}</span></div>
                <div class="hint">of {len(months_to_date)}</div>
              </div>
              <div class="khair-kpi danger" style="--i:1;padding:14px">
                <div class="head"><div class="label">Pending</div><div class="ic">!</div></div>
                <div class="value" style="font-size:22px"><span>{unpaid_n}</span></div>
                <div class="hint">behind</div>
              </div>
              <div class="khair-kpi primary" style="--i:2;padding:14px">
                <div class="head"><div class="label">Total paid</div><div class="ic">✦</div></div>
                <div class="value" style="font-size:22px"><span class="cur">BHD</span><span>{total_paid:,.0f}</span></div>
                <div class="hint">all months</div>
              </div>
              <div class="khair-kpi warn" style="--i:3;padding:14px">
                <div class="head"><div class="label">Outstanding</div><div class="ic">◆</div></div>
                <div class="value" style="font-size:22px"><span class="cur">BHD</span><span>{due:,.0f}</span></div>
                <div class="hint">{len(um)} × BHD {int(fee)}</div>
              </div>
            </div>
            """)

            st.html('<div class="khair-section-heading">Month-by-month</div>')
            st.html(render_month_grid(row, months))

            st.html('<div class="khair-section-heading">Reminder message</div>')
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
            msg2 = st.text_area("Message", value=default_msg, height=200, key=f"rem_msg_{pick}",
                                label_visibility="collapsed")
            phone = st.text_input("WhatsApp number",
                                  placeholder="Bahrain 8-digit or full code",
                                  value=str(row.get("Phone", "") or ""),
                                  key=f"rem_phone_{pick}")
            norm = normalize_phone(phone)
            if norm:
                st.link_button(f"💬 Open WhatsApp for {pick}",
                               f"https://wa.me/{norm}?text={quote(msg2)}", type="primary")
            else:
                st.caption("Enter a valid number — 8-digit Bahrain numbers get +973 automatically.")

    with tab_email:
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
                                        value=f"Khair reminder · {month_label(selected_month)}")
                body = st.text_area("Body", height=180,
                                    value=f"🌿 Khair Group Fund | {month_label(selected_month)}\n\n"
                                          f"Friendly reminder: our records show pending contributions.\n\n"
                                          f"💳 IBAN: {iban or 'Not listed'}\n\n"
                                          f"Thanks and Regards,\nKhair Group Fund")
                if picks:
                    recipients = [opts[p] for p in picks]
                    mailto = (f"mailto:?bcc={quote(','.join(recipients))}"
                              f"&subject={quote(subject)}&body={quote(body)}")
                    st.link_button(f"✉️ Send · {len(picks)} member(s)", mailto, type="primary")

# ═══════════════════════════════════════════════════════════════
# REPORTS
# ═══════════════════════════════════════════════════════════════
elif page == "reports":
    st.html(f"""
    <div class="khair-eyebrow">Reports</div>
    <h1 class="khair-title">Reports</h1>
    <p class="khair-sub">Filter and export PDFs.</p>
    """)

    f1, f2 = st.columns([1, 1])
    with f1:
        report_month = st.selectbox("Month", months, index=len(months) - 1,
                                    format_func=month_label, key="rep_month")
    with f2:
        report_status = st.selectbox("Status",
                                     ["All members", "Paid this month", "Pending this month", "Has any pending"],
                                     key="rep_status")

    f3, f4 = st.columns([1, 1.3])
    with f3:
        report_sort = st.selectbox("Sort by",
                                   ["Name", "Most pending", "Highest contributed", "Highest outstanding"],
                                   key="rep_sort")
    with f4:
        report_search = st.text_input("Search", placeholder="Type a name…", key="rep_search",
                                      label_visibility="collapsed")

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
    for _, r in data["monthly"].iloc[::-1].iterrows():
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
        <div class="head"><div class="label">Shown</div><div class="ic">👥</div></div>
        <div class="value"><span>{f_total}</span></div>
        <div class="hint">{month_label(report_month)}</div>
      </div>
      <div class="khair-kpi" style="--i:1">
        <div class="head"><div class="label">Contributed</div><div class="ic">✦</div></div>
        <div class="value"><span class="cur">BHD</span><span>{f_collected:,.2f}</span></div>
        <div class="hint">Total sum</div>
      </div>
      <div class="khair-kpi danger" style="--i:2">
        <div class="head"><div class="label">Pending</div><div class="ic">!</div></div>
        <div class="value"><span>{f_due}</span></div>
        <div class="hint">Members</div>
      </div>
      <div class="khair-kpi warn" style="--i:3">
        <div class="head"><div class="label">Outstanding</div><div class="ic">◆</div></div>
        <div class="value"><span class="cur">BHD</span><span>{float(rep['Outstanding'].sum()):,.2f}</span></div>
        <div class="hint">Total</div>
      </div>
    </section>
    """)

    tab_members, tab_pending, tab_pdf = st.tabs(["👥 Members", "⏳ Pending", "📄 PDF"])

    with tab_members:
        if rep.empty:
            st.info("No members match the filters.")
        else:
            for i, (_, r) in enumerate(rep.iterrows()):
                dot_cls = "active" if r["Status"] == "Active" else "inactive"
                this_cls = "paid" if r["This month"] == "Paid" else "pending"
                st.html(f"""
                <a class="khair-list-row" href="?page=reports&view_member={quote(r['Name'])}"
                   style="--i:{i};text-decoration:none;grid-template-columns:1fr auto auto auto;">
                  <div class="name"><span class="khair-dot {dot_cls}" style="margin-right:6px"></span>{r['Name']}</div>
                  <span class="khair-amount">BHD {r['Contributed']:,.0f}</span>
                  <span class="khair-badge {'warn' if r['Unpaid months'] > 0 else 'ok'}">{int(r['Unpaid months'])}</span>
                  <span class="khair-amount" style="color:var(--danger)">BHD {r['Outstanding']:,.0f}</span>
                </a>
                """)

    with tab_pending:
        if not pending_filtered:
            st.success(f"Everyone is paid through {month_label(report_month)} 🎉")
        else:
            st.html(f"""
            <div style="margin-bottom:12px;font-size:12.5px;color:var(--muted)">
              {len(pending_filtered)} members with pending months through {month_label(report_month)}
            </div>
            """)
            for i, (name, months_n, months_str, due_str) in enumerate(pending_filtered):
                st_name = members.loc[members["Name"] == name, "Status"]
                st_val = st_name.iloc[0] if not st_name.empty else "Active"
                dot_cls = "active" if st_val == "Active" else "inactive"
                badge_cls = "danger" if int(months_n) >= 3 else "warn"
                st.html(f"""
                <a class="khair-list-row" href="?page=reports&view_member={quote(name)}"
                   style="--i:{i};text-decoration:none;grid-template-columns:1fr auto auto;">
                  <div>
                    <div class="name"><span class="khair-dot {dot_cls}" style="margin-right:6px"></span>{name}</div>
                    <div class="months">{months_str}</div>
                  </div>
                  <span class="khair-badge {badge_cls}">{months_n} mo</span>
                  <span class="khair-amount" style="color:var(--danger)">BHD {due_str}</span>
                </a>
                """)

    with tab_pdf:
        sub_label = f"{month_label(report_month)} · {report_status}"
        rep_cols = ["Name", "Status", "Registration fee", "Paid months", "Unpaid months", "Contributed", "Outstanding", "This month"]
        rep_rows = clean_rows(rep[rep_cols])

        reports = [
            {
                "icon": "👥", "title": "Filtered Member Report",
                "desc": "Members matching current filters.",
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
                "desc": "Monthly totals vs target.",
                "file": "khair-monthly-collections.pdf",
                "pdf": lambda: make_pdf("Monthly Collections", month_label(report_month),
                    [("Monthly totals", ["Month", "Collected (BHD)", "Paid", "Expected (BHD)"], monthly_rows)]),
            },
            {
                "icon": "💰", "title": "Fund Ledger",
                "desc": "Balance, collection, expenses.",
                "file": "khair-ledger.pdf",
                "pdf": lambda: make_pdf("Fund Ledger", month_label(report_month),
                    [("Ledger", ["Item", "Amount (BHD)"], ledger_rows)]),
            },
            {
                "icon": "◆", "title": "Gold Portfolio",
                "desc": "Holdings, live rate, P/L.",
                "file": "khair-gold.pdf",
                "pdf": lambda: make_pdf("Gold Portfolio",
                    f"{month_label(report_month)} · {gold['rate_date'] if gold else 'unavailable'}",
                    [("Gold", ["Holding", "Weight (g)", "Live/g", "Buy/g", "Cost", "Value", "P/L"],
                      gold_rows or [["No gold data", "—", "—", "—", "—", "—", "—"]])]),
            },
            {
                "icon": "⏳", "title": "Pending Members",
                "desc": "Pending months per member.",
                "file": f"khair-pending-{report_month.lower()}.pdf",
                "pdf": lambda: make_pdf("Pending Members", sub_label,
                    [("Pending", ["Member", "Months", "Pending month names", "Amount due"],
                      pending_filtered or [["None", "0", "—", "0.00"]])]),
            },
            {
                "icon": "📊", "title": "Complete Summary",
                "desc": "All-in-one report.",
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
                "desc": "WhatsApp summary as PDF.",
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
                "desc": "Monthly collected vs target.",
                "file": "khair-trends.pdf",
                "pdf": lambda: make_pdf("Trend & Comparison", month_label(report_month),
                    [("Trend", ["Month", "Collected", "Paid", "Expected"], monthly_rows)]),
            },
        ]

        for row_start in range(0, len(reports), 2):
            c1, c2 = st.columns(2)
            for col, idx in [(c1, row_start), (c2, row_start + 1)]:
                if idx >= len(reports):
                    continue
                r = reports[idx]
                with col:
                    st.html(f"""
                    <div class="khair-report-tile" style="--i:{idx};margin-bottom:8px">
                      <div class="icon">{r['icon']}</div>
                      <div class="t-body">
                        <div class="t-title">{r['title']}</div>
                        <div class="t-desc">{r['desc']}</div>
                      </div>
                    </div>
                    """)
                    st.download_button(
                        "📄 Download",
                        data=r["pdf"](),
                        file_name=r["file"],
                        mime="application/pdf",
                        key=f"dl_pdf_{idx}",
                        use_container_width=True,
                    )

        st.html('<div class="khair-section-heading" style="margin-top:20px">CSV Downloads</div>')
        csv1, csv2, csv3 = st.columns(3)
        with csv1:
            st.download_button(
                "📥 Members",
                data=rep.to_csv(index=False).encode("utf-8-sig"),
                file_name=f"khair-members-{report_month.lower()}.csv",
                mime="text/csv", use_container_width=True,
            )
        with csv2:
            st.download_button(
                "📥 Monthly",
                data=data["monthly"].to_csv(index=False).encode("utf-8-sig"),
                file_name=f"khair-monthly-{report_month.lower()}.csv",
                mime="text/csv", use_container_width=True,
            )
        with csv3:
            ledger_csv = "\n".join(f"{k},{v}" for k, v in data["ledger"].items()).encode("utf-8")
            st.download_button(
                "📥 Ledger",
                data=ledger_csv,
                file_name=f"khair-ledger-{report_month.lower()}.csv",
                mime="text/csv", use_container_width=True,
            )