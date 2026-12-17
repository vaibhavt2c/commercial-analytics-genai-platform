from __future__ import annotations

import json
import hashlib
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy import delete

from cagip.analytics import (
    ap_summary, anomaly_review_map, detect_anomalies, duplicate_invoices, filter_transactions,
    forecast_spend, load_invoices, load_suppliers, load_transactions, monthly_spend,
    quality_summary, spend_summary, supplier_summary,
)
from cagip.auth import ROLES, require_role_value
from cagip.copilot import SUPPORTED, answer_question
from cagip.db import (
    anomaly_reviews, audit_events, frame, get_engine, ingestion_runs, init_db, reports,
    row_count, suppliers, transactions, invoices, write_rows,
)
from cagip.ingestion import (
    DATASETS, UploadValidationError, detect_dataset, ingest_dataframe, ingest_upload,
    prepare_dataset_frame, read_upload_file, suggest_column_mapping,
)
from cagip.reports import build_report
from cagip.settings import DEFAULT_ROLE, MAX_UPLOAD_MB, SOURCE_DATABASE_URL
from cagip.sources import SourceDatabaseError, SourceTable, list_source_tables, read_source_table
from cagip.synthetic import seed_database

st.set_page_config(
    page_title="CAGIP · Commercial Intelligence",
    page_icon="◈",
    layout="wide",
    initial_sidebar_state="expanded",
)

if "dark_mode" not in st.session_state:
    st.session_state.dark_mode = False

THEME = {
    "dark": bool(st.session_state.dark_mode),
    "ink": "#e8edf7" if st.session_state.dark_mode else "#142238",
    "muted": "#a7b3c6" if st.session_state.dark_mode else "#607086",
    "blue": "#83a5ff" if st.session_state.dark_mode else "#2459d3",
    "line": "#2d3b52" if st.session_state.dark_mode else "#e4e9f0",
    "canvas": "#0d1524" if st.session_state.dark_mode else "#f5f7fa",
    "surface": "#141f31" if st.session_state.dark_mode else "#ffffff",
    "surface_alt": "#1b2940" if st.session_state.dark_mode else "#eef2f8",
    "green": "#73c7a6" if st.session_state.dark_mode else "#378568",
    "amber": "#edc66f" if st.session_state.dark_mode else "#946b17",
}

st.markdown(f"""
<style>
:root {{ --ink:{THEME["ink"]}; --muted:{THEME["muted"]}; --blue:{THEME["blue"]}; --line:{THEME["line"]}; --canvas:{THEME["canvas"]}; --surface:{THEME["surface"]}; --surface-alt:{THEME["surface_alt"]}; --green:{THEME["green"]}; --amber:{THEME["amber"]}; }}
</style>
""", unsafe_allow_html=True)

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@500;600;700;800&display=swap');
html, body, [class*="css"] { font-family:'DM Sans',sans-serif; color:var(--ink); background:var(--canvas)!important; }
#root, .stApp, [data-testid="stAppViewContainer"] { width:100%!important; max-width:100%!important; min-width:0!important; overflow-x:hidden!important; }
 .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"], [data-testid="stHeader"] { background-color:var(--canvas)!important; }
.stMainBlockContainer, [data-testid="stMainBlockContainer"], section.main .block-container { width:100%!important; max-width:100%!important; min-width:0!important; padding:1rem clamp(12px,2.2vw,32px) 2rem!important; }
section[data-testid="stSidebar"] { background:var(--surface)!important; color:var(--ink)!important; border-right:1px solid var(--line); }
section[data-testid="stSidebar"] .block-container { padding-top:1.2rem; }
[data-testid="stAppViewContainer"] label, [data-testid="stSidebar"] label { color:var(--ink)!important; }
[data-baseweb="select"] > div, [data-testid="stTextInput"] input, [data-testid="stTextArea"] textarea,
[data-testid="stDateInput"] input { background:var(--surface)!important; color:var(--ink)!important; border-color:var(--line)!important; }
[data-testid="stDataFrame"], [data-testid="stTable"] { background:var(--surface)!important; }
[data-testid="stAppViewContainer"] .stMarkdown p, [data-testid="stSidebar"] .stMarkdown p { color:inherit; }
[data-testid="stAppViewContainer"] .stAlert { background:var(--surface)!important; color:var(--ink)!important; }
button[data-testid="baseButton-secondary"] { background:var(--surface)!important; color:var(--ink)!important; border-color:var(--line)!important; }
h1,h2,h3 { font-family:'Manrope',sans-serif; letter-spacing:-.035em; color:var(--ink)!important; }
[data-testid="stAppViewContainer"] h1, [data-testid="stAppViewContainer"] h2, [data-testid="stAppViewContainer"] h3 { color:var(--ink)!important; }
h1 { font-size:2rem!important; font-weight:800!important; }
h2 { font-size:1.25rem!important; font-weight:750!important; }
[data-testid="stMetric"] { background:var(--surface); border:1px solid var(--line); padding:15px 17px; border-radius:11px; box-shadow:0 2px 8px rgba(20,34,56,.025); min-height:112px; transition:transform 200ms ease-out,border-color 200ms ease-out,box-shadow 200ms ease-out; }
[data-testid="stMetric"]:hover { transform:translateY(-2px); border-color:var(--blue); box-shadow:0 8px 20px rgba(20,34,56,.08); }
[data-testid="stMetric"] { min-width:0!important; overflow-wrap:anywhere; }
[data-testid="stMetricLabel"] { color:var(--muted)!important; font-size:.78rem!important; font-weight:600!important; letter-spacing:.02em; }
[data-testid="stMetricValue"] { color:var(--ink)!important; font-family:'Manrope',sans-serif; font-size:1.65rem!important; font-weight:800!important; }
[data-testid="stMetricDelta"] { font-size:.76rem!important; }
.eyebrow { color:var(--blue); text-transform:uppercase; font-size:.68rem; letter-spacing:.14em; font-weight:800; margin-bottom:.25rem; }
.page-subtitle { color:var(--muted); font-size:.91rem; margin-top:-.7rem; margin-bottom:1.1rem; }
.section-label { border-bottom:1px solid var(--line); padding-bottom:.55rem; margin:1.15rem 0 .75rem; }
.notice { background:var(--surface); border:1px solid var(--line); border-left:3px solid var(--blue); border-radius:8px; padding:12px 15px; color:var(--muted); font-size:.88rem; }
.risk-note { background:var(--surface-alt); border:1px solid var(--line); border-radius:8px; padding:11px 14px; color:var(--amber); font-size:.84rem; }
.brand-mark { display:flex; align-items:center; gap:10px; padding:4px 2px 18px; }
.brand-icon { display:grid; place-items:center; width:36px; height:36px; color:#fff; background:#142238; border-radius:10px; font-size:17px; font-weight:800; }
.brand-word { font:800 1rem 'Manrope',sans-serif; color:var(--ink); letter-spacing:-.04em; }
.brand-sub { font-size:.61rem; color:var(--muted); letter-spacing:.11em; text-transform:uppercase; font-weight:700; }
div[data-testid="stDataFrame"] { border:1px solid var(--line); border-radius:9px; overflow:auto; max-width:100%; }
div[data-testid="stPlotlyChart"], .js-plotly-plot { width:100%!important; max-width:100%!important; min-width:0!important; }
div.stButton > button { border-radius:7px; font-weight:650; transition:transform 180ms ease-out,box-shadow 180ms ease-out,border-color 180ms ease-out; }
div.stButton > button:hover { transform:translateY(-1px); box-shadow:0 5px 14px rgba(20,34,56,.1); }
div.stButton > button:focus-visible, a:focus-visible { outline:3px solid var(--blue)!important; outline-offset:2px!important; }
.stTabs [data-baseweb="tab"] { font-weight:600; }
.workspace-topbar { display:flex; align-items:center; gap:.45rem; color:var(--muted); font-size:.77rem; text-transform:uppercase; font-weight:700; letter-spacing:.08em; }
.workspace-topbar strong { color:var(--ink); }
.landing-nav { display:flex; justify-content:space-between; align-items:center; gap:.7rem; padding:.25rem 0 .9rem; }
.landing-nav a { color:var(--muted); text-decoration:none; font-size:.85rem; font-weight:650; }
.landing-nav a:hover { color:var(--blue); }
.st-key-landing-hero { background:radial-gradient(ellipse 420px 340px at var(--hero-light-x,86%) var(--hero-light-y,12%),rgba(62,107,206,.24),transparent 78%),linear-gradient(125deg,#0b1730 4%,#14264a 74%,#18345d 100%); color:#f5f7fc; border-radius:16px; padding:clamp(20px,4vw,48px)!important; border:1px solid rgba(182,204,255,.13); box-shadow:0 18px 48px rgba(11,23,48,.16); overflow:hidden; position:relative; }
.st-key-landing-hero:before { content:""; position:absolute; width:320px; height:320px; right:-130px; top:-170px; border:1px solid rgba(255,255,255,.09); border-radius:50%; box-shadow:0 0 0 36px rgba(255,255,255,.025),0 0 0 72px rgba(255,255,255,.018); pointer-events:none; }
.st-key-landing-hero h1,.st-key-landing-hero h2,.st-key-landing-hero h3 { color:#f5f7fc!important; }
.hero-kicker { color:#a9c2ff; font-size:.72rem; text-transform:uppercase; letter-spacing:.16em; font-weight:800; }
.hero-copy { color:#c2cde0; font-size:1.02rem; line-height:1.65; max-width:650px; }
.hero-demo-label { display:inline-block; color:#d5e0f4; background:rgba(255,255,255,.09); border:1px solid rgba(255,255,255,.16); border-radius:20px; padding:5px 10px; font-size:.72rem; font-weight:700; }
.st-key-hero-preview { background:rgba(255,255,255,.97); border:1px solid rgba(255,255,255,.2); border-radius:12px; padding:16px!important; box-shadow:0 16px 36px rgba(3,10,26,.22); }
.st-key-hero-preview [data-testid="stMetric"] { min-height:82px; padding:10px 12px; box-shadow:none; }
.st-key-hero-preview [data-testid="stMetricValue"] { font-size:1.2rem!important; }
.st-key-hero-preview [data-testid="stMetricLabel"] { font-size:.66rem!important; }
.st-key-hero-preview [data-testid="stCaptionContainer"] { color:#65748b; }
[class*="st-key-feature-card-"] { height:100%; padding:16px!important; background:var(--surface); border:1px solid var(--line); border-radius:11px; transition:transform 220ms ease-out,border-color 220ms ease-out,box-shadow 220ms ease-out; }
[class*="st-key-feature-card-"]:hover { transform:translateY(-3px); border-color:var(--blue); box-shadow:0 12px 26px rgba(20,35,70,.09); }
[class*="st-key-feature-card-"] h3 { font-size:1.02rem!important; }
.feature-icon { display:inline-grid; place-items:center; width:34px; height:34px; border-radius:9px; color:var(--blue); background:var(--surface-alt); font-weight:800; }
.workflow-step { height:100%; padding:13px 15px; border-left:2px solid var(--blue); background:var(--surface); border-radius:0 8px 8px 0; }
.workflow-step strong { display:block; color:var(--ink); font-size:.88rem; }
.workflow-step span { color:var(--muted); font-size:.77rem; }
.landing-section { scroll-margin-top:1.5rem; }
.landing-about { padding:18px 20px; border-top:1px solid var(--line); background:var(--surface-alt); border-radius:10px; }
@media (prefers-reduced-motion: reduce) { *,*::before,*::after { scroll-behavior:auto!important; animation-duration:.01ms!important; transition-duration:.01ms!important; } }
@media (max-width: 900px) {
  div[data-testid="stHorizontalBlock"] { display:grid!important; grid-template-columns:repeat(2,minmax(0,1fr))!important; gap:.75rem!important; }
  div[data-testid="stHorizontalBlock"]:has(> div[data-testid="stColumn"]:nth-child(5)) { grid-template-columns:repeat(3,minmax(0,1fr))!important; }
  div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] { width:100%!important; min-width:0!important; max-width:100%!important; flex:none!important; }
}
@media (max-width: 600px) {
  .stMainBlockContainer, [data-testid="stMainBlockContainer"], section.main .block-container { padding: .5rem 12px 1.5rem!important; }
  div[data-testid="stHorizontalBlock"] { grid-template-columns:minmax(0,1fr)!important; gap:.6rem!important; }
  div[data-testid="stHorizontalBlock"]:has(> div[data-testid="stColumn"]:nth-child(5)) { grid-template-columns:minmax(0,1fr)!important; }
  div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] { width:100%!important; min-width:0!important; max-width:100%!important; }
  h1 {font-size:1.55rem!important; line-height:1.18!important;}
  [data-testid="stMetricValue"] {font-size:1.35rem!important;}
  [data-testid="stPlotlyChart"] .modebar-container {display:none!important;}
  .stChatInput, [data-testid="stChatInput"] { max-width:100%!important; }
  .st-key-landing-hero { padding:20px!important; border-radius:12px; }
  .st-key-landing-hero:before { display:none; }
  .landing-nav { flex-wrap:wrap; }
  .landing-nav a { font-size:.76rem; }
}
.st-key-mobile-navigation { display:none!important; }
@media (max-width: 900px) {
  section[data-testid="stSidebar"] { display:none!important; }
  .st-key-mobile-navigation { display:block!important; width:100%!important; padding:0 12px .5rem!important; }
  .st-key-mobile-navigation [data-testid="stSelectbox"] { width:100%!important; }
  header button[aria-label="Expand sidebar"], header button[aria-label="Collapse sidebar"] { display:none!important; }
  .st-key-copilot-latest-result { position:fixed!important; top:72px!important; left:12px!important; right:12px!important; width:auto!important; max-height:min(72vh,620px); overflow-y:auto; z-index:100; background:var(--surface)!important; color:var(--ink)!important; padding:10px 12px!important; border:1px solid var(--line); border-radius:11px; box-shadow:0 8px 24px rgba(20,34,56,.16); }
}
@media (min-width: 901px) {
  body:has(.st-key-landing-page) section[data-testid="stSidebar"] { display:none!important; }
}
</style>
""", unsafe_allow_html=True)

WELCOME = "Welcome"
NAV_GROUPS = {
    "OVERVIEW": ["Executive Overview"],
    "ANALYTICS": [
        "Spend Intelligence", "Supplier Analytics", "Accounts Payable",
        "Risk & Anomaly Detection", "Forecasting",
    ],
    "AI WORKSPACE": ["AI Copilot"],
    "MANAGEMENT": ["Data Quality", "Reports", "Administration"],
}
NAV = [item for entries in NAV_GROUPS.values() for item in entries]
ALL_PAGES = [WELCOME, *NAV]
PAGE_ICONS = {
    "Executive Overview": "◉", "Spend Intelligence": "↗", "Supplier Analytics": "◇",
    "Accounts Payable": "▤", "Risk & Anomaly Detection": "△", "Forecasting": "⌁",
    "AI Copilot": "✳", "Data Quality": "◌", "Reports": "▱", "Administration": "⚙",
}
PAGE_TITLES = {
    "Executive Overview": "Executive Overview", "Spend Intelligence": "Spend Intelligence",
    "Supplier Analytics": "Supplier Analytics", "Accounts Payable": "Accounts Payable",
    "Risk & Anomaly Detection": "Risk & Anomaly Detection", "Forecasting": "Spend Forecast",
    "AI Copilot": "AI Business Copilot", "Data Quality": "Data Quality & Ingestion",
    "Reports": "Reports", "Administration": "Administration",
}

@st.cache_resource
def bootstrap() -> bool:
    init_db()
    seed_database()
    return True


bootstrap()

if "active_page" not in st.session_state:
    st.session_state.active_page = WELCOME
for nav_key in ("sidebar_page", "mobile_page"):
    if st.session_state.get(nav_key) != st.session_state.active_page:
        st.session_state[nav_key] = st.session_state.active_page


def _set_active_page_from_mobile() -> None:
    st.session_state.active_page = st.session_state.mobile_page


def _set_active_page_from_header() -> None:
    st.session_state.active_page = st.session_state.workspace_jump


def _open_page(target: str) -> None:
    st.session_state.active_page = target
    st.rerun()


page = st.session_state.active_page
role = st.session_state.get("demo_role", DEFAULT_ROLE)
date_from, date_to = None, None
with st.sidebar:
    st.markdown("""
    <div class="brand-mark"><div class="brand-icon">◈</div><div><div class="brand-word">CAGIP</div>
    <div class="brand-sub">Commercial Intelligence</div></div></div>
    """, unsafe_allow_html=True)
    if page != WELCOME:
        for group, destinations in NAV_GROUPS.items():
            st.markdown(f'<div class="eyebrow">{group}</div>', unsafe_allow_html=True)
            for destination in destinations:
                marker = "●" if destination == page else PAGE_ICONS[destination]
                if st.button(
                    f"{marker}  {destination}",
                    key=f"sidebar-{destination.lower().replace(' ', '-').replace('&', 'and')}",
                    width="stretch",
                    type="primary" if destination == page else "secondary",
                ):
                    _open_page(destination)
        st.divider()
        st.markdown("**◉ Synthetic demo**")
        st.caption("Local data · no external AI")
        role = st.selectbox(
            "Demo role", ROLES, index=ROLES.index(DEFAULT_ROLE) if DEFAULT_ROLE in ROLES else 1,
            key="demo_role",
        )
        st.caption("Role switch is simulated; not production authentication.")
        if page in {"Executive Overview", "Spend Intelligence", "Supplier Analytics"}:
            tx_for_range = load_transactions()
            if not tx_for_range.empty:
                min_day = tx_for_range.transaction_date.min().date()
                max_day = tx_for_range.transaction_date.max().date()
                current_range = st.date_input("Transaction period", value=(min_day, max_day),
                                              min_value=min_day, max_value=max_day, key="global_period")
                if isinstance(current_range, tuple) and len(current_range) == 2:
                    date_from, date_to = current_range
                else:
                    date_from, date_to = min_day, max_day
            else:
                date_from, date_to = date.today() - timedelta(days=30), date.today()
        st.divider()
        st.caption("◉  Local SQLite · read-only analytics")

with st.container(key="mobile-navigation"):
    st.markdown('<div class="eyebrow">Navigation</div>', unsafe_allow_html=True)
    st.selectbox("Current page", ALL_PAGES, label_visibility="collapsed", key="mobile_page",
                 on_change=_set_active_page_from_mobile)
page = st.session_state.active_page


def audit(action: str, detail: str) -> None:
    from cagip.db import log_event
    log_event(action, detail, actor=f"demo.{role.lower()}", role=role)


def header(title: str, subtitle: str, tag: str = "COMMERCIAL ANALYTICS") -> None:
    st.markdown(f'<div class="eyebrow">{tag}</div>', unsafe_allow_html=True)
    st.title(title)
    st.markdown(f'<div class="page-subtitle">{subtitle}</div>', unsafe_allow_html=True)


def usd(value: float, digits: int = 0) -> str:
    return f"${value:,.{digits}f}"


def chart_theme(fig: go.Figure, height: int = 330) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=8, r=8, t=22, b=8),
        paper_bgcolor="rgba(255,255,255,0)", plot_bgcolor="rgba(255,255,255,0)",
        font=dict(family="DM Sans", color=THEME["muted"], size=11),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        hoverlabel=dict(bgcolor="#142238", font_color="white"),
    )
    fig.update_xaxes(showgrid=False, linecolor=THEME["line"], tickfont_size=10)
    fig.update_yaxes(showgrid=True, gridcolor=THEME["line"], zeroline=False, tickfont_size=10)
    return fig


def workspace_shell() -> None:
    if st.session_state.get("workspace_jump") != st.session_state.active_page:
        st.session_state.workspace_jump = st.session_state.active_page
    with st.container(key="workspace-shell"):
        context, jump, status, theme = st.columns([1.2, 2.4, 1.4, 1.0], vertical_alignment="center")
        with context:
            st.markdown(
                f'<div class="workspace-topbar">WORKSPACE <span>›</span> <strong>{PAGE_TITLES.get(page, page)}</strong></div>',
                unsafe_allow_html=True,
            )
        with jump:
            st.selectbox(
                "Jump to a workspace view", ALL_PAGES, label_visibility="collapsed",
                key="workspace_jump", on_change=_set_active_page_from_header,
            )
        with status:
            flags = len(detect_anomalies(load_transactions()))
            st.caption(f"Local dataset · {flags} review flags · {role}")
        with theme:
            st.toggle("Dark mode", key="dark_mode")


def _landing_feature(feature: dict[str, str], column) -> None:
    with column:
        with st.container(key=f"feature-card-{feature['key']}"):
            st.markdown(f'<span class="feature-icon">{feature["icon"]}</span>', unsafe_allow_html=True)
            st.markdown(f"### {feature['title']}")
            st.markdown(feature["description"])
            st.caption(feature["detail"])
            if st.button(
                f"Open {feature['action_label']}  →",
                key=f"feature-open-{feature['key']}",
                width="stretch",
            ):
                _open_page(feature["page"])


def landing_page() -> None:
    with st.container(key="landing-page"):
        nav_brand, nav_links, nav_action = st.columns([1.15, 2.7, 1.1], vertical_alignment="center")
        with nav_brand:
            st.markdown(
                '<div class="brand-mark"><div class="brand-icon">◈</div><div><div class="brand-word">CAGIP</div>'
                '<div class="brand-sub">Commercial Intelligence</div></div></div>',
                unsafe_allow_html=True,
            )
        with nav_links:
            st.markdown(
                '<div class="landing-nav"><a href="#product">Product</a><a href="#features">Features</a>'
                '<a href="#ai-capabilities">AI Capabilities</a><a href="#about">About</a></div>',
                unsafe_allow_html=True,
            )
        with nav_action:
            if st.button("Open Workspace", type="primary", width="stretch", key="landing-open-workspace"):
                _open_page("Executive Overview")

        st.markdown('<div id="product" class="landing-section"></div>', unsafe_allow_html=True)
        with st.container(key="landing-hero"):
            st.html("""
            <script>
            (() => {
              if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
              const hero = document.currentScript?.parentElement?.closest('[class*="st-key-landing-hero"]');
              if (!hero) return;
              let frame = 0;
              let pointerX = 0;
              let pointerY = 0;
              hero.addEventListener("pointermove", (event) => {
                const bounds = hero.getBoundingClientRect();
                pointerX = event.clientX - bounds.left;
                pointerY = event.clientY - bounds.top;
                if (frame) return;
                frame = requestAnimationFrame(() => {
                  hero.style.setProperty("--hero-light-x", `${pointerX}px`);
                  hero.style.setProperty("--hero-light-y", `${pointerY}px`);
                  frame = 0;
                });
              }, { passive: true });
              hero.addEventListener("pointerleave", () => {
                hero.style.setProperty("--hero-light-x", "86%");
                hero.style.setProperty("--hero-light-y", "12%");
              }, { passive: true });
            })();
            </script>
            """, unsafe_allow_javascript=True)
            left, right = st.columns([1.2, 1], gap="large", vertical_alignment="center")
            with left:
                st.markdown('<div class="hero-kicker">Commercial analytics, made actionable</div>', unsafe_allow_html=True)
                st.markdown("# Turn Commercial Data Into Business Intelligence.")
                st.markdown(
                    '<div class="hero-copy">Analyze commercial spending, monitor supplier performance, optimize '
                    'accounts payable, and uncover actionable insights with grounded, local analytics.</div>',
                    unsafe_allow_html=True,
                )
                st.write("")
                st.markdown('<span class="hero-demo-label">Synthetic demo data · local only</span>', unsafe_allow_html=True)
                st.write("")
                explore, feature_link = st.columns([1, 1])
                with explore:
                    if st.button("Explore Workspace", type="primary", width="stretch", key="landing-explore-workspace"):
                        _open_page("Executive Overview")
                with feature_link:
                    st.markdown("[Explore Features ↓](#features)")
            with right:
                transactions_data = load_transactions()
                invoices_data = load_invoices()
                supplier_data = load_suppliers()
                spend = spend_summary(transactions_data)
                ap = ap_summary(invoices_data)
                with st.container(key="hero-preview"):
                    st.caption("PLATFORM PREVIEW · SYNTHETIC PORTFOLIO")
                    kpi_a, kpi_b, kpi_c = st.columns(3)
                    kpi_a.metric("Portfolio spend", usd(spend["total_spend"]))
                    kpi_b.metric("Suppliers", f"{len(supplier_data):,}")
                    kpi_c.metric("Open AP", usd(ap["outstanding"]))
                    monthly = monthly_spend(transactions_data)
                    if not monthly.empty:
                        trend = px.area(monthly, x="month", y="amount", color_discrete_sequence=["#315fda"])
                        trend.update_traces(line=dict(width=2), fillcolor="rgba(49,95,218,.12)")
                        trend.update_yaxes(tickprefix="$", tickformat="~s", title=None)
                        trend.update_xaxes(title=None)
                        st.plotly_chart(
                            chart_theme(trend, 175), width="stretch",
                            config={"displayModeBar": False, "responsive": True},
                        )
                    st.caption("Illustrative local data · not a live feed")

        st.write("")
        st.markdown('<div id="features" class="landing-section"></div>', unsafe_allow_html=True)
        st.markdown("## A clearer view of your commercial portfolio")
        st.markdown(
            '<div class="page-subtitle">Move from transaction detail to decisions with six practical, data-backed workspaces.</div>',
            unsafe_allow_html=True,
        )
        features = [
            {
                "key": "spend", "icon": "↗", "title": "Commercial Spend Intelligence",
                "description": "Trace spend trends across departments, suppliers, and categories.",
                "detail": "Explore actual loaded transaction data and period filters.",
                "action_label": "spend analytics", "page": "Spend Intelligence",
            },
            {
                "key": "suppliers", "icon": "◇", "title": "Supplier Intelligence",
                "description": "Understand supplier concentration and portfolio relationships.",
                "detail": "Ranked supplier spend, profile, and invoice context.",
                "action_label": "supplier analytics", "page": "Supplier Analytics",
            },
            {
                "key": "payables", "icon": "▤", "title": "Accounts Payable Analytics",
                "description": "Review liabilities, payment status, and late invoice queues.",
                "detail": "Overdue and duplicate candidates remain review leads.",
                "action_label": "accounts payable", "page": "Accounts Payable",
            },
            {
                "key": "risk", "icon": "△", "title": "Risk & Anomaly Detection",
                "description": "Surface unusually large transactions with a transparent rule.",
                "detail": "Flags are leads for analyst review, never proof of misconduct.",
                "action_label": "risk review", "page": "Risk & Anomaly Detection",
            },
            {
                "key": "copilot", "icon": "✳", "title": "AI Business Copilot",
                "description": "Ask supported questions against loaded local analytics tables.",
                "detail": "Fixed intent handlers; no external LLM or free-form SQL.",
                "action_label": "the copilot", "page": "AI Copilot",
            },
            {
                "key": "reports", "icon": "▱", "title": "Intelligent Reporting",
                "description": "Create point-in-time summaries for spend, suppliers, and AP.",
                "detail": "Generate and export a data-backed JSON report.",
                "action_label": "reporting", "page": "Reports",
            },
        ]
        feature_columns = st.columns(3, gap="medium")
        for index, feature in enumerate(features):
            _landing_feature(feature, feature_columns[index % 3])

        st.write("")
        st.markdown("## From raw data to a better decision")
        workflow = st.columns(4, gap="small")
        for column, (number, title, caption) in zip(
            workflow,
            [
                ("01", "Connect data", "Load a local CSV or use the synthetic demo."),
                ("02", "Analyze", "Filter spend, suppliers, and invoice performance."),
                ("03", "Discover", "Review trends and explainable rule-based flags."),
                ("04", "Decide", "Export a report or record a human review."),
            ],
        ):
            with column:
                st.markdown(
                    f'<div class="workflow-step"><strong>{number} &nbsp; {title}</strong><span>{caption}</span></div>',
                    unsafe_allow_html=True,
                )

        st.markdown('<div id="ai-capabilities" class="landing-section"></div>', unsafe_allow_html=True)
        st.write("")
        with st.container(border=True):
            st.markdown("### AI capabilities, with clear boundaries")
            st.markdown(
                "The Business Copilot maps supported question patterns to fixed local analytics functions. "
                "Responses include available evidence and are not generated by an external model. "
                "Unsupported questions are refused; document retrieval and agent automation are not available."
            )

        st.markdown('<div id="about" class="landing-section"></div>', unsafe_allow_html=True)
        st.write("")
        st.markdown(
            '<div class="landing-about"><b>About this demo</b><br>'
            'CAGIP is a local commercial analytics portfolio demo using synthetic data. Risk flags are review leads, '
            'not proof. The AI Copilot is fixed, local bounded analytics—not an LLM or RAG system. There is no real '
            'authentication, enterprise identity, payment execution, or live external data connection.</div>',
            unsafe_allow_html=True,
        )


def get_filtered_transactions() -> pd.DataFrame:
    return filter_transactions(
        load_transactions(), date_from, date_to,
        st.session_state.get("department_filter"), st.session_state.get("supplier_filter"),
        st.session_state.get("category_filter"),
    )


def executive_overview() -> None:
    header("Good morning. Here’s the picture.", "A decision-ready view of commercial spend and payables across your synthetic portfolio.")
    tx = filter_transactions(load_transactions(), date_from, date_to)
    inv = load_invoices()
    suppliers_data = load_suppliers()
    summary, ap = spend_summary(tx), ap_summary(inv)
    alerts = detect_anomalies(tx)
    concentration = float(supplier_summary(tx, suppliers_data).head(5).share_pct.sum()) if not tx.empty else 0
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("TRANSACTION SPEND", usd(summary["total_spend"]), f"{summary['transaction_count']:,} records")
    k2.metric("ACTIVE SUPPLIERS", f"{(suppliers_data.supplier_status == 'Active').sum():,}", f"{len(suppliers_data):,} in directory")
    k3.metric("INVOICES", f"{ap['invoice_count']:,}", f"{ap['paid_rate_pct']:.0f}% paid")
    k4.metric("OUTSTANDING AP", usd(ap["outstanding"]), f"{ap['overdue_count']:,} past due", delta_color="inverse")
    k5.metric("NEEDS REVIEW", f"{len(alerts):,}", "high-value rule flags", delta_color="inverse")

    left, right = st.columns([1.7, 1], gap="medium")
    with left:
        st.markdown('<div class="section-label"><h2>Spend trajectory</h2></div>', unsafe_allow_html=True)
        history = monthly_spend(tx)
        if history.empty:
            st.info("No transactions in this period. Adjust the date range or upload a dataset.")
        else:
            fig = px.area(history, x="month", y="amount", color_discrete_sequence=["#2459d3"])
            fig.update_traces(line=dict(width=2.5), fillcolor="rgba(36,89,211,.10)")
            fig.update_yaxes(tickprefix="$", tickformat="~s")
            st.plotly_chart(chart_theme(fig, 320), width="stretch")
            if len(history) > 1:
                latest, previous = history.iloc[-1], history.iloc[-2]
                change = ((latest.amount / previous.amount) - 1) * 100 if previous.amount else 0
                st.markdown(
                    f'<div class="notice"><b>What changed:</b> {latest.month:%b %Y} spend was {usd(latest.amount)} '
                    f'({change:+.1f}% vs. {previous.month:%b}). Top-five suppliers represent {concentration:.1f}% of this period’s spend.</div>',
                    unsafe_allow_html=True,
                )
    with right:
        st.markdown('<div class="section-label"><h2>Spend mix</h2></div>', unsafe_allow_html=True)
        category = tx.groupby("category", as_index=False).amount.sum().sort_values("amount", ascending=False) if not tx.empty else pd.DataFrame()
        if category.empty:
            st.info("Category breakdown appears when transactions are available.")
        else:
            fig = px.pie(category, names="category", values="amount", hole=.68,
                         color_discrete_sequence=["#2459d3", "#5d83e5", "#89a5ed", "#59a88c", "#e7b04d", "#8a9bad", "#d27a66", "#b8c2ce"])
            fig.update_traces(textinfo="percent", textfont_size=10, marker=dict(line=dict(color="white", width=2)))
            st.plotly_chart(chart_theme(fig, 250), width="stretch")
            st.caption("Transaction amount by merchant category")
        st.metric("TOP-FIVE SUPPLIER SHARE", f"{concentration:.1f}%", "of filtered period spend")

    left, right = st.columns([1.15, 1], gap="medium")
    with left:
        st.markdown('<div class="section-label"><h2>Largest supplier relationships</h2></div>', unsafe_allow_html=True)
        top = supplier_summary(tx, suppliers_data).head(6)
        if top.empty:
            st.info("Supplier ranking will appear when spend data is available.")
        else:
            display = top[["supplier_name", "spend", "share_pct"]].copy()
            display.columns = ["Supplier", "Spend", "Portfolio share"]
            display["Spend"] = display.Spend.map(lambda x: usd(x))
            display["Portfolio share"] = display["Portfolio share"].map(lambda x: f"{x:.1f}%")
            st.dataframe(display, hide_index=True, width="stretch")
    with right:
        st.markdown('<div class="section-label"><h2>Needs review</h2></div>', unsafe_allow_html=True)
        if alerts.empty:
            st.success("No high-value rule flags in this period.")
        else:
            for _, item in alerts.head(3).iterrows():
                st.markdown(f"**{usd(item.amount)} · {item.category}**  \n{item.transaction_date:%d %b %Y} · {item.reason}")
                st.divider()
        st.caption("Flags are indicators for analyst review, not a determination of misconduct.")


def spend_page() -> None:
    header("Spend intelligence", "Find what is moving, where it is going, and which category deserves a closer look.")
    full = load_transactions()
    if full.empty:
        st.info("No spend data loaded yet. Visit Data Quality to upload a CSV or restore the synthetic demo.")
        return
    c1, c2, c3 = st.columns(3)
    with c1:
        st.selectbox("Department", ["All departments", *sorted(full.department.dropna().unique())], key="department_filter")
    with c2:
        st.selectbox("Supplier", ["All suppliers", *sorted(full.supplier_id.dropna().unique())], key="supplier_filter")
    with c3:
        st.selectbox("Category", ["All categories", *sorted(full.category.dropna().unique())], key="category_filter")
    tx = get_filtered_transactions()
    summary = spend_summary(tx)
    a, b, c, d = st.columns(4)
    a.metric("FILTERED SPEND", usd(summary["total_spend"]))
    b.metric("TRANSACTIONS", f"{summary['transaction_count']:,}")
    c.metric("AVERAGE TICKET", usd(summary["average_transaction"], 0))
    d.metric("LATEST MONTH CHANGE", f"{summary['monthly_growth_pct']:+.1f}%", delta_color="normal")
    monthly = monthly_spend(tx)
    if monthly.empty:
        st.info("No transactions match the current filters.")
        return
    left, right = st.columns([1.5, 1])
    with left:
        st.subheader("Monthly trend")
        fig = px.bar(monthly, x="month", y="amount", color_discrete_sequence=["#2459d3"])
        fig.update_yaxes(tickprefix="$", tickformat="~s")
        st.plotly_chart(chart_theme(fig, 340), width="stretch")
    with right:
        st.subheader("Department allocation")
        dept = tx.groupby("department", as_index=False).amount.sum().sort_values("amount")
        fig = px.bar(dept.tail(9), x="amount", y="department", orientation="h", color_discrete_sequence=["#4f78da"])
        fig.update_xaxes(tickprefix="$", tickformat="~s")
        st.plotly_chart(chart_theme(fig, 340), width="stretch")
    st.subheader("Category pulse")
    by_cat = tx.groupby("category", as_index=False).agg(spend=("amount", "sum"), tx_count=("amount", "size"), avg_ticket=("amount", "mean"))
    by_cat["share"] = by_cat.spend / by_cat.spend.sum() * 100
    st.dataframe(by_cat.sort_values("spend", ascending=False).rename(columns={
        "category": "Category", "spend": "Spend (USD)", "tx_count": "Transactions", "avg_ticket": "Average ticket", "share": "Share"
    }), hide_index=True, width="stretch", column_config={
        "Spend (USD)": st.column_config.NumberColumn(format="$%,.0f"),
        "Average ticket": st.column_config.NumberColumn(format="$%,.0f"),
        "Share": st.column_config.NumberColumn(format="%.1f%%"),
    })


def supplier_page() -> None:
    header("Supplier analytics", "Supplier concentration and transaction performance. Prioritize review using traceable spend context.")
    tx = filter_transactions(load_transactions(), date_from, date_to)
    directory = load_suppliers()
    ranked = supplier_summary(tx, directory)
    if ranked.empty:
        st.info("No supplier spend available for the selected period.")
        return
    top_share = ranked.head(5).share_pct.sum()
    c1, c2, c3 = st.columns(3)
    c1.metric("SUPPLIERS WITH SPEND", f"{len(ranked):,}")
    c2.metric("TOP FIVE CONCENTRATION", f"{top_share:.1f}%", "share of period spend")
    c3.metric("AVERAGE PER SUPPLIER", usd(ranked.spend.mean()))
    left, right = st.columns([1.25, 1])
    with left:
        st.subheader("Spend leaders")
        chart = px.bar(ranked.head(12).sort_values("spend"), x="spend", y="supplier_name", orientation="h",
                       color="share_pct", color_continuous_scale=["#b6c8f6", "#2459d3"])
        chart.update_xaxes(tickprefix="$", tickformat="~s")
        st.plotly_chart(chart_theme(chart, 400), width="stretch")
    with right:
        st.subheader("Supplier profile")
        options = ranked.supplier_id.tolist()
        selected = st.selectbox("Choose a supplier", options, format_func=lambda key: ranked.loc[ranked.supplier_id == key, "supplier_name"].iloc[0])
        record = ranked[ranked.supplier_id == selected].iloc[0]
        st.metric("PERIOD SPEND", usd(record.spend))
        st.metric("PORTFOLIO SHARE", f"{record.share_pct:.2f}%")
        st.caption(f"{record.supplier_category or 'Category not provided'} · {record.country or 'Country not provided'}")
        inv = load_invoices()
        supplier_inv = inv[inv.supplier_id == selected] if not inv.empty else inv
        if not supplier_inv.empty:
            st.caption(f"{len(supplier_inv):,} invoices · {int((supplier_inv.invoice_status == 'Overdue').sum())} marked overdue")
    view = ranked[["supplier_id", "supplier_name", "supplier_category", "country", "spend", "share_pct", "transactions"]].copy()
    view.columns = ["ID", "Supplier", "Category", "Country", "Spend (USD)", "Share %", "Transactions"]
    st.dataframe(view, hide_index=True, width="stretch")


def ap_page() -> None:
    header("Accounts payable", "Open liabilities, overdue queues, duplicate invoice candidates, and payment operations.")
    inv = load_invoices()
    if inv.empty:
        st.info("No invoices found. Upload an invoice CSV or restore the demo dataset.")
        return
    summary = ap_summary(inv)
    a, b, c, d, e, f = st.columns(6)
    a.metric("INVOICE VALUE", usd(summary["invoice_total"]))
    b.metric("OUTSTANDING", usd(summary["outstanding"]))
    c.metric("OVERDUE AMOUNT", usd(summary["overdue_amount"]), delta_color="inverse")
    d.metric("PAID RATE", f"{summary['paid_rate_pct']:.1f}%")
    e.metric("PAID ON TIME", f"{summary['on_time_paid_pct']:.1f}%")
    f.metric("AVG. PROCESSING", f"{summary['avg_processing_days']:.1f} days")
    t1, t2, t3 = st.tabs(["Invoice status", "Overdue queue", "Duplicate candidates"])
    with t1:
        status = inv.groupby("invoice_status", as_index=False).agg(count=("invoice_id", "size"), amount=("invoice_amount", "sum"))
        left, right = st.columns([1, 1.3])
        with left:
            fig = px.pie(status, names="invoice_status", values="count", hole=.6,
                         color="invoice_status", color_discrete_map={"Paid": "#58a284", "Open": "#6484d5", "Overdue": "#d27a66"})
            st.plotly_chart(chart_theme(fig, 300), width="stretch")
        with right:
            st.dataframe(status.rename(columns={"invoice_status": "Status", "count": "Invoices", "amount": "Amount (USD)"}),
                         hide_index=True, width="stretch",
                         column_config={"Amount (USD)": st.column_config.NumberColumn(format="$%,.0f")})
    with t2:
        overdue = inv[(inv.invoice_status == "Overdue") | ((inv.invoice_status != "Paid") & (inv.due_date < pd.Timestamp.today().normalize()))].copy()
        if overdue.empty:
            st.success("No overdue invoices in the loaded data.")
        else:
            overdue = overdue.merge(load_suppliers()[["supplier_id", "supplier_name"]], on="supplier_id", how="left")
            overdue["days_late"] = (pd.Timestamp.today().normalize() - overdue.due_date).dt.days.clip(lower=0)
            overdue = overdue.sort_values(["days_late", "invoice_amount"], ascending=False)
            st.dataframe(overdue[["invoice_number", "supplier_name", "invoice_date", "due_date", "days_late", "invoice_amount", "invoice_status"]]
                         .rename(columns={"invoice_number": "Invoice", "supplier_name": "Supplier", "invoice_date": "Invoice date",
                                          "due_date": "Due date", "days_late": "Days late", "invoice_amount": "Amount USD", "invoice_status": "Status"})
                         .head(200), hide_index=True, width="stretch",
                         column_config={"Amount USD": st.column_config.NumberColumn(format="$%,.2f")})
            st.caption("Overdue status in this synthetic dataset is illustrative; verify supplier terms and invoice state.")
    with t3:
        duplicates = duplicate_invoices(inv)
        if duplicates.empty:
            st.success("No duplicate invoice candidates found.")
        else:
            st.warning(f"{duplicates.shape[0]} rows share the same supplier and invoice number. These are candidates for human review, not confirmed duplicate payments.")
            st.dataframe(duplicates[["invoice_number", "supplier_id", "invoice_date", "invoice_amount", "invoice_status"]],
                         hide_index=True, width="stretch")


def risk_page() -> None:
    header("Risk & anomaly detection", "A transparent ruleset surfaces transactions for analyst review—not findings of fraud.")
    tx = filter_transactions(load_transactions(), date_from, date_to) if date_from else load_transactions()
    alerts = detect_anomalies(tx)
    reviews = anomaly_review_map()
    st.markdown('<div class="risk-note"><b>Rule v1:</b> transaction amount is at least $20,000 and at least 8× the median for its merchant category. Every flag is explainable and needs human review.</div>', unsafe_allow_html=True)
    st.write("")
    a, b, c = st.columns(3)
    a.metric("FLAGS IN PERIOD", f"{len(alerts):,}")
    b.metric("UNDER INVESTIGATION", sum(1 for item in reviews.values() if item["status"] == "Investigating"))
    c.metric("RESOLVED / DISMISSED", sum(1 for item in reviews.values() if item["status"] in {"Resolved", "False positive"}))
    if alerts.empty:
        st.success("No transactions meet this rule in the selected period.")
        return
    alerts = alerts.copy()
    alerts["review_status"] = alerts.transaction_id.map(lambda item: reviews.get(item, {}).get("status", "Open"))
    st.dataframe(alerts[["transaction_id", "transaction_date", "supplier_id", "department", "category", "amount", "reason", "review_status"]]
                 .rename(columns={"transaction_id": "Transaction", "transaction_date": "Date", "supplier_id": "Supplier",
                                  "department": "Department", "category": "Category", "amount": "Amount USD",
                                  "reason": "Why flagged", "review_status": "Review status"}),
                 hide_index=True, width="stretch",
                 column_config={"Amount USD": st.column_config.NumberColumn(format="$%,.2f")})
    options = alerts.transaction_id.tolist()
    selected = st.selectbox("Review a flagged transaction", options)
    status = st.selectbox("Set review status", ["Investigating", "Resolved", "False positive"])
    note = st.text_input("Analyst note (optional)", max_chars=500, placeholder="Add context or outcome")
    allowed = role in {"Admin", "Analyst"}
    if st.button("Save review", type="primary", disabled=not allowed):
        require_role_value(role, "review")
        with get_engine().begin() as connection:
            connection.execute(delete(anomaly_reviews).where(anomaly_reviews.c.transaction_id == selected))
            connection.execute(anomaly_reviews.insert().values(
                transaction_id=selected, status=status, note=note,
                reviewed_by=role, updated_at=pd.Timestamp.now(tz="UTC").isoformat(),
            ))
        audit("anomaly.review", f"{selected} marked {status}")
        st.success("Review decision recorded.")
        st.rerun()
    if not allowed:
        st.caption("Manager role is view-only for anomaly investigations.")


def forecast_page() -> None:
    header("Spend forecast", "A seasonal-naive benchmark to anchor planning—not an autonomous prediction.")
    history = monthly_spend(load_transactions())
    if history.empty:
        st.info("Load transactions to generate a forecast.")
        return
    periods = st.slider("Forecast horizon (months)", 1, 12, 6)
    prediction, metrics = forecast_spend(history, periods)
    a, b, c = st.columns(3)
    a.metric("METHOD", "Seasonal naive")
    b.metric("BACKTEST MAE", usd(metrics["mae"]))
    c.metric("BACKTEST RMSE", usd(metrics["rmse"]))
    actual = history.rename(columns={"amount": "value"}).assign(series="Actual")
    expected = prediction.rename(columns={"forecast": "value"}).assign(series="Baseline forecast")
    chart = go.Figure()
    chart.add_trace(go.Scatter(x=actual.month, y=actual.value, name="Actual", mode="lines+markers",
                               line=dict(color="#2459d3", width=2.5), marker=dict(size=5)))
    chart.add_trace(go.Scatter(x=expected.month, y=expected.value, name="Baseline", mode="lines+markers",
                               line=dict(color="#4f967d", width=2, dash="dash"), marker=dict(size=6)))
    chart.add_trace(go.Scatter(x=prediction.month, y=prediction.upper, mode="lines", line=dict(width=0),
                               showlegend=False, hoverinfo="skip"))
    chart.add_trace(go.Scatter(x=prediction.month, y=prediction.lower, mode="lines", line=dict(width=0),
                               fill="tonexty", fillcolor="rgba(89,168,140,.16)", name="Indicative interval"))
    chart.update_yaxes(tickprefix="$", tickformat="~s")
    st.plotly_chart(chart_theme(chart, 390), width="stretch")
    st.markdown('<div class="notice"><b>Method note:</b> forecast uses prior same-calendar-month spend averages. Historical backtest compares months against earlier observations of that same month. Shaded interval uses historical seasonal variability and is indicative, not a calibrated statistical confidence interval.</div>', unsafe_allow_html=True)
    st.dataframe(prediction.rename(columns={"month": "Month", "forecast": "Baseline (USD)", "lower": "Indicative lower", "upper": "Indicative upper"}),
                 hide_index=True, width="stretch",
                 column_config={key: st.column_config.NumberColumn(format="$%,.0f") for key in ["Baseline (USD)", "Indicative lower", "Indicative upper"]})


def copilot_page() -> None:
    header("AI analytics copilot", "Ask a bounded business question. Answers are calculated locally from the currently loaded synthetic tables.")
    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []
    latest = st.session_state.get("latest_copilot_response")
    suggestions = ["What was total spend?", "Which suppliers have the highest spend?", "Which invoices are overdue?"]

    def ask(question: str) -> None:
        result = answer_question(question, actor=f"demo.{role.lower()}", role=role)
        st.session_state.chat_history.append((question, result))
        st.session_state.latest_copilot_response = (question, result)
        st.rerun()

    def suggestion_buttons() -> None:
        columns = st.columns(3)
        for column, question in zip(columns, suggestions):
            with column:
                if st.button(question, width="stretch"):
                    ask(question)

    if latest:
        st.caption("Safe demo mode · local rule-based analytics · no external LLM, free-form SQL, or database writes.")
        question, result = latest
        with st.container(border=True, key="copilot-latest-result"):
            answer_title, dismiss = st.columns([5, 1])
            with answer_title:
                st.markdown("#### Latest answer")
            with dismiss:
                if st.button("Close", key="copilot-dismiss-answer", width="stretch"):
                    st.session_state.pop("latest_copilot_response", None)
                    st.rerun()
            st.caption(f"Question: {question}")
            st.markdown(result["answer"])
            st.caption(result.get("mode", "Local bounded analytics"))
            if result.get("rows"):
                st.dataframe(pd.DataFrame(result["rows"]), hide_index=True, width="stretch", height=190)
            if result.get("evidence"):
                st.caption("Evidence: " + " · ".join(result["evidence"]))
            if result.get("recipe"):
                st.code(result["recipe"], language="sql" if result["recipe"].startswith("SELECT") else "text")
        with st.expander("Try another question"):
            suggestion_buttons()
        previous = st.session_state.chat_history[:-1]
        if previous:
            with st.expander("Earlier conversation"):
                for previous_question, previous_result in previous:
                    st.markdown(f"**{previous_question}**")
                    st.write(previous_result["answer"])
    else:
        st.markdown('<div class="notice"><b>Safe demo mode:</b> no LLM, external service, free-form SQL generation, or database writes. Supported intents use fixed analytics functions and display an illustrative query recipe only.</div>', unsafe_allow_html=True)
        st.subheader("Try a question")
        suggestion_buttons()
        st.info("Choose a suggested question or ask your own. The response, result rows, and evidence recipe will appear here, grounded in the local synthetic tables.")

    prompt = st.chat_input("Ask about spend, suppliers, departments, AP, or flagged transactions")
    if prompt:
        ask(prompt)
    if st.button("Clear conversation"):
        st.session_state.chat_history = []
        st.session_state.pop("latest_copilot_response", None)
        st.rerun()
    with st.expander("Supported question patterns"):
        st.write(" • ".join(SUPPORTED))
        st.caption("No document uploads or policy retrieval in this version. Unsupported requests receive a safe refusal.")


def _source_database_url() -> str:
    if SOURCE_DATABASE_URL:
        return SOURCE_DATABASE_URL
    try:
        return str(st.secrets.get("CAGIP_SOURCE_DATABASE_URL", "")).strip()
    except FileNotFoundError:
        return ""


def _render_brain_import(data: pd.DataFrame, source_name: str, source_key: str) -> None:
    dataset_suggestion, dataset_scores = detect_dataset(data)
    dataset_options = list(DATASETS)
    default_index = dataset_options.index(dataset_suggestion) if dataset_suggestion else 0
    if dataset_suggestion:
        st.caption(
            f"Brain Engine suggests **{dataset_suggestion}** "
            f"({dataset_scores[dataset_suggestion]}% required-field match). Confirm or change it below."
        )
    else:
        st.info("Brain Engine could not confidently identify a dataset type. Choose one to continue.")
    dataset = st.selectbox(
        "Dataset type",
        dataset_options,
        index=default_index,
        key=f"brain-dataset-{source_key}",
    )
    suggestions = suggest_column_mapping(dataset, data)
    mapping: dict[str, str | None] = {}
    with st.expander("Review detected column mappings", expanded=True):
        st.caption("Matches use column names, common aliases, data types, and sample values. Review each target before importing.")
        fields = list(DATASETS[dataset].columns.keys())
        columns = st.columns(2)
        for index, field in enumerate(fields):
            suggestion = suggestions[field]
            options = [None, *data.columns]
            suggested_source = suggestion["source"]
            selected_index = options.index(suggested_source) if suggested_source in options else 0
            selected = columns[index % 2].selectbox(
                f"{field} · {suggestion['confidence']}% match"
                if suggestion["source"] is not None
                else f"{field} · no match",
                options,
                index=selected_index,
                format_func=lambda source: "— Not mapped —" if source is None else str(source),
                help=(
                    f"Suggested from {suggested_source!r}: {suggestion['reason']}. "
                    "This match score is a heuristic, not a probability."
                    if suggested_source is not None
                    else "No confident automatic match; select a source field if appropriate."
                ),
                key=f"brain-map-{source_key}-{dataset}-{field}",
            )
            mapping[field] = selected
        high_confidence = sum(
            suggestion["source"] is not None and suggestion["confidence"] >= 90
            for suggestion in suggestions.values()
        )
        st.caption(f"{high_confidence} of {len(fields)} fields have high-confidence automatic matches.")

    try:
        prepared = prepare_dataset_frame(dataset, data, mapping)
    except UploadValidationError as exc:
        st.error(f"Mapping or validation issue: {exc}")
        return

    st.caption(f"Preview · {len(prepared):,} rows · showing up to 10")
    st.dataframe(prepared.head(10), hide_index=True, width="stretch")
    st.warning(f"Importing replaces the existing {dataset} dataset. Review the mapping and preview before continuing.")
    if st.button("Confirm and import", type="primary", key=f"brain-import-{source_key}-{dataset}"):
        try:
            require_role_value(role, "upload")
            result = ingest_dataframe(
                dataset,
                data,
                source_name=source_name,
                actor=f"demo.{role.lower()}",
                role=role,
                column_mapping=mapping,
            )
            mapped_count = sum(source is not None for source in result["column_mapping"].values())
            st.success(
                f"Loaded {result['rows_loaded']:,} {dataset} rows using "
                f"{mapped_count} mapped columns."
            )
            st.session_state.pop("source_preview", None)
            st.rerun()
        except PermissionError:
            st.error("Your selected demo role cannot import data. Choose Admin or Analyst.")
        except UploadValidationError as exc:
            audit("data.upload.failed", f"{dataset}: validation rejected ({str(exc)[:200]})")
            st.error(str(exc))


def quality_page() -> None:
    header("Data quality & ingestion", "Validate what is loaded, inspect refresh history, and bring your own data.")
    quality = quality_summary()
    a, b, c, d = st.columns(4)
    a.metric("RECORDS PROCESSED", f"{quality['records_processed']:,}")
    b.metric("MISSING REQUIRED FIELDS", f"{quality['missing_values']:,}", f"{quality['missing_pct']:.2f}% of records")
    c.metric("DUPLICATE INVOICE ROWS", f"{quality['duplicate_invoice_rows']:,}")
    d.metric("QUALITY STATUS", quality["status"])
    st.caption(f"Latest transaction / invoice date in loaded dataset: {quality['last_refresh']}. This is not a live source refresh timestamp.")
    t1, t2, t3 = st.tabs(["Upload a dataset", "Connect a database", "Dataset status & history"])
    with t1:
        st.markdown("**Supported datasets:** suppliers, transactions, invoices. Importing replaces that local table.")
        st.caption(f"CSV or XLSX · maximum {MAX_UPLOAD_MB} MB · up to 100,000 rows.")
        template_dataset = st.selectbox(
            "Template dataset",
            ["transactions", "invoices", "suppliers"],
            key="template_dataset",
        )
        templates = {
            "transactions": "transaction_id,transaction_date,supplier_id,department,category,amount,currency,transaction_status\nTX-1,2026-01-05,SUP-0001,Finance,Technology,420.50,USD,Posted\n",
            "invoices": "invoice_id,invoice_number,supplier_id,department,invoice_date,due_date,invoice_amount,invoice_status\nINV-1,AC-100001,SUP-0001,Finance,2026-01-05,2026-02-04,420.50,Open\n",
            "suppliers": "supplier_id,supplier_name,supplier_category,country,supplier_status\nSUP-0001,Northstar Systems,Technology,United States,Active\n",
        }
        st.download_button(
            "Download CSV template",
            templates[template_dataset],
            file_name=f"{template_dataset}_template.csv",
            mime="text/csv",
        )
        uploaded = st.file_uploader("Choose CSV or Excel file", type=["csv", "xlsx"], key="upload_data")
        if uploaded is not None:
            content = uploaded.getvalue()
            st.caption(f"{uploaded.name} · {uploaded.size:,} bytes")
            try:
                data = read_upload_file(uploaded.name, content)
            except UploadValidationError as exc:
                st.error(str(exc))
            else:
                source_key = hashlib.sha256(content).hexdigest()[:12]
                _render_brain_import(data, uploaded.name, source_key)
        if role not in {"Admin", "Analyst"}:
            st.info("Manager role is view-only and cannot import data.")
    with t2:
        st.markdown("Set `CAGIP_SOURCE_DATABASE_URL` in your local `.env` or Streamlit secrets to connect a source.")
        st.caption(
            "The connector reads table/view data only (up to 100,000 rows, 25 MB estimated, and 200 columns). "
            "Use a read-only database account; imports replace the selected local dataset."
        )
        if role not in {"Admin", "Analyst"}:
            st.session_state.pop("source_preview", None)
            st.session_state.pop("source_tables", None)
            st.info("Manager role is view-only and cannot inspect or import source database data.")
        else:
            source_url = _source_database_url()
            if not source_url:
                st.session_state.pop("source_preview", None)
                st.session_state.pop("source_tables", None)
                st.info("No source database is configured. Add `CAGIP_SOURCE_DATABASE_URL` and rerun the app.")
            elif st.button("Connect & inspect tables", key="source-connect"):
                st.session_state.pop("source_preview", None)
                try:
                    tables = list_source_tables(source_url)
                    st.session_state["source_tables"] = tables
                    if tables:
                        st.success(f"Found {len(tables)} readable tables or views.")
                    else:
                        st.info("The connected source has no readable tables or views.")
                except SourceDatabaseError as exc:
                    st.session_state["source_tables"] = []
                    st.error(str(exc))
            source_tables = st.session_state.get("source_tables", [])
            if source_tables:
                selected_source = st.selectbox(
                    "Source table or view",
                    source_tables,
                    format_func=lambda source: f"{source.label} ({source.kind})",
                    key="source-table",
                )
                if st.button("Read source preview", key="source-preview"):
                    try:
                        source_data = read_source_table(source_url, selected_source)
                        st.session_state["source_preview"] = (selected_source, source_data)
                    except SourceDatabaseError as exc:
                        st.session_state.pop("source_preview", None)
                        st.error(str(exc))
                preview = st.session_state.get("source_preview")
                if preview and preview[0] == selected_source:
                    source_data = preview[1]
                    source_key = hashlib.sha256(selected_source.label.encode()).hexdigest()[:12]
                    st.caption(f"Read-only source sample · {len(source_data):,} rows")
                    _render_brain_import(
                        source_data,
                        f"database {selected_source.label}",
                        source_key,
                    )
    with t3:
        st.subheader("Loaded datasets")
        status = pd.DataFrame([
            {"Dataset": "Suppliers", "Rows": row_count(suppliers), "Role": "Supplier reference"},
            {"Dataset": "Transactions", "Rows": row_count(transactions), "Role": "Spend analytics"},
            {"Dataset": "Invoices", "Rows": row_count(invoices), "Role": "AP monitoring"},
        ])
        st.dataframe(status, hide_index=True, width="stretch")
        history = frame(ingestion_runs)
        if history.empty:
            st.info("No file or database ingestions recorded yet. Initial synthetic seed is not recorded as an import.")
        else:
            st.subheader("Ingestion history")
            st.dataframe(history.sort_values("created_at", ascending=False).head(50), hide_index=True, width="stretch")
        st.markdown('<div class="notice"><b>Demo data:</b> locally generated synthetic transactions include seasonality, supplier concentration, six high-value rule-review scenarios, eight duplicate invoice pairs, 120 deliberately late settled invoices, and a small number of intentionally incomplete supplier attributes.</div>', unsafe_allow_html=True)


def reports_page() -> None:
    header("Reports", "Generate a point-in-time, synthetic-data summary for review or export.")
    report_type = st.selectbox("Report pack", ["Executive Summary", "Spend Report", "Supplier Performance", "AP Performance", "Data Quality"])
    period = st.text_input("Reporting period label", "All available data")
    st.caption("The period is a label only. Report calculations use all currently loaded rows; choose a descriptive label accordingly.")
    if st.button("Generate report", type="primary"):
        result = build_report(report_type, period, actor=f"demo.{role.lower()}")
        st.session_state["latest_report"] = result
    result = st.session_state.get("latest_report")
    if result:
        st.success(f"{result['report_type']} generated · report #{result['report_id']} · {result['generated_at']}")
        st.json({key: value for key, value in result.items() if key != "content"})
        st.download_button("Download JSON report", result["content"], file_name=f"cagip_{result['report_type'].lower().replace(' ', '_')}_{result['report_id']}.json",
                           mime="application/json")
    history = frame(reports)
    st.subheader("Recent report history")
    if history.empty:
        st.info("No reports have been generated.")
    else:
        st.dataframe(history.drop(columns=["content"]).sort_values("created_at", ascending=False).head(50),
                     hide_index=True, width="stretch")
    st.caption("Exports are JSON only in this MVP. PDF and scheduled delivery are not implemented.")


def admin_page() -> None:
    header("Administration", "Local demo controls, system status, and audit events.")
    if role != "Admin":
        st.warning("Administration and audit history are restricted to the Admin demo role.")
        return
    a, b, c = st.columns(3)
    a.metric("DATABASE", "Connected")
    b.metric("STORAGE", "SQLite" if "sqlite" in str(get_engine().url) else "PostgreSQL")
    c.metric("ACCESS MODE", "Demo role switch")
    st.markdown('<div class="risk-note"><b>Access note:</b> role-based feature gates are enforced by the local API and reflected in the UI. The selectable demo role is not a login system and does not provide production identity or password security.</div>', unsafe_allow_html=True)
    st.subheader("Data footprint")
    st.dataframe(pd.DataFrame([
        {"Table": "suppliers", "Rows": row_count(suppliers)},
        {"Table": "transactions", "Rows": row_count(transactions)},
        {"Table": "invoices", "Rows": row_count(invoices)},
        {"Table": "anomaly reviews", "Rows": row_count(anomaly_reviews)},
        {"Table": "audit events", "Rows": row_count(audit_events)},
    ]), hide_index=True, width="stretch")
    st.subheader("Recent audit events")
    events = frame(audit_events)
    if events.empty:
        st.info("No audit events have been recorded.")
    else:
        st.dataframe(events.sort_values("event_time", ascending=False).head(100), hide_index=True, width="stretch")
    if st.button("Restore synthetic demo dataset", type="secondary"):
        seed_database(force=True)
        audit("demo.reset", "Synthetic dataset regenerated")
        st.success("Synthetic data restored. Local review history and audit history are retained.")
        st.rerun()


def main() -> None:
    handlers = {
        WELCOME: landing_page,
        "Executive Overview": executive_overview,
        "Spend Intelligence": spend_page,
        "Supplier Analytics": supplier_page,
        "Accounts Payable": ap_page,
        "Risk & Anomaly Detection": risk_page,
        "Forecasting": forecast_page,
        "AI Copilot": copilot_page,
        "Data Quality": quality_page,
        "Reports": reports_page,
        "Administration": admin_page,
    }
    if page != WELCOME:
        workspace_shell()
    try:
        handlers[page]()
    except Exception as exc:
        st.error("This view could not be loaded. Check the local database and the selected filters, then refresh.")
        st.caption(f"Diagnostic: {type(exc).__name__}: {exc}")


main()
