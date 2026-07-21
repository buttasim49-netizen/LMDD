"""
MERIDIAN — Market Intelligence Desk
====================================
A Streamlit dashboard that fetches live news for major currencies, commodities,
metals and top US stocks, plus a macro/policy headline watch — all fetched
server-side (Python), which avoids the browser CORS problem entirely.

DATA SOURCES (all free, no API key required for the core app):
  - Yahoo Finance, via the `yfinance` package — per-instrument headlines.
    Yahoo aggregates wire content from Bloomberg, Reuters, Associated Press,
    Investor's Business Daily, Barron's, Motley Fool and others, and the
    publisher name is shown on every headline so you can see exactly which
    outlet it came from.
  - MarketWatch, CNBC Markets, Investing.com, and Business Recorder RSS feeds
    — aggregated into a "Market Headlines" watch, with a macro/policy filter
    (Fed, ECB, CPI, payrolls, OPEC, etc.)

Note on sourcing: Bloomberg, Reuters and the WSJ don't publish free, complete
RSS/API feeds of their own (they're subscription businesses) — there's no
legitimate free way around that. This app surfaces their content wherever
Yahoo's aggregation attributes a headline to them, and otherwise draws on
free wire-quality sources (MarketWatch, CNBC, Investing.com, Business
Recorder). If you have Bloomberg/Reuters Eikon access through work, that
would be a strictly better upstream source and could replace the yfinance
calls in fetch_instrument_news() below.

OPTIONAL — AI sentiment tagging:
  Set an ANTHROPIC_API_KEY environment variable and `pip install anthropic`
  to get a real Claude-generated Bullish/Bearish/Neutral tag per instrument,
  based on that instrument's fetched headlines. Without a key, the app still
  runs fine and falls back to a transparent keyword-based heuristic (clearly
  labeled as such in the UI — it is not pretending to be AI).

RUN LOCALLY:
    pip install -r requirements.txt
    streamlit run meridian_desk.py

DEPLOY (same flow as your COT terminal):
    Push this file + requirements.txt to a GitHub repo, then deploy on
    Streamlit Community Cloud pointing at meridian_desk.py.
"""

import os
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests
import feedparser
import streamlit as st

try:
    import yfinance as yf
except ImportError:
    yf = None

try:
    from streamlit_autorefresh import st_autorefresh
    HAS_AUTOREFRESH = True
except ImportError:
    HAS_AUTOREFRESH = False

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
try:
    import anthropic
    HAS_ANTHROPIC = bool(ANTHROPIC_API_KEY)
except ImportError:
    HAS_ANTHROPIC = False

SENTIMENT_MODEL = "claude-haiku-4-5-20251001"  # fast/cheap, fine for a one-word tag

# ---------------------------------------------------------------------------
# CONFIG — edit these to change what the desk tracks
# ---------------------------------------------------------------------------
CURRENCIES = [
    {"symbol": "USD", "name": "US Dollar",            "yf_ticker": "DX-Y.NYB"},
    {"symbol": "EUR", "name": "Euro",                 "yf_ticker": "EURUSD=X"},
    {"symbol": "GBP", "name": "British Pound",        "yf_ticker": "GBPUSD=X"},
    {"symbol": "JPY", "name": "Japanese Yen",         "yf_ticker": "JPY=X"},
    {"symbol": "CHF", "name": "Swiss Franc",          "yf_ticker": "CHF=X"},
    {"symbol": "AUD", "name": "Australian Dollar",    "yf_ticker": "AUDUSD=X"},
    {"symbol": "CAD", "name": "Canadian Dollar",      "yf_ticker": "CAD=X"},
    {"symbol": "NZD", "name": "New Zealand Dollar",   "yf_ticker": "NZDUSD=X"},
]
# Note: Yahoo doesn't offer single-currency-only news feeds, so each non-USD
# currency uses its major USD-cross ticker as the closest available proxy.

COMMODITIES = [
    {"symbol": "WTI",     "name": "WTI Crude Oil",  "yf_ticker": "CL=F"},
    {"symbol": "BRENT",   "name": "Brent Crude Oil", "yf_ticker": "BZ=F"},
    {"symbol": "NATGAS",  "name": "Natural Gas",     "yf_ticker": "NG=F"},
    {"symbol": "WHEAT",   "name": "Wheat",           "yf_ticker": "ZW=F"},
    {"symbol": "COFFEE",  "name": "Coffee",          "yf_ticker": "KC=F"},
]

METALS = [
    {"symbol": "XAU/USD", "name": "Gold",      "yf_ticker": "GC=F"},
    {"symbol": "XAG/USD", "name": "Silver",    "yf_ticker": "SI=F"},
    {"symbol": "XPT/USD", "name": "Platinum",  "yf_ticker": "PL=F"},
    {"symbol": "XPD/USD", "name": "Palladium", "yf_ticker": "PA=F"},
    {"symbol": "COPPER",  "name": "Copper",    "yf_ticker": "HG=F"},
]

US_STOCKS = [
    {"symbol": "AAPL",  "name": "Apple Inc.",              "yf_ticker": "AAPL"},
    {"symbol": "MSFT",  "name": "Microsoft Corp.",          "yf_ticker": "MSFT"},
    {"symbol": "NVDA",  "name": "NVIDIA Corp.",             "yf_ticker": "NVDA"},
    {"symbol": "GOOGL", "name": "Alphabet Inc.",            "yf_ticker": "GOOGL"},
    {"symbol": "AMZN",  "name": "Amazon.com Inc.",          "yf_ticker": "AMZN"},
    {"symbol": "META",  "name": "Meta Platforms Inc.",      "yf_ticker": "META"},
    {"symbol": "TSLA",  "name": "Tesla Inc.",               "yf_ticker": "TSLA"},
    {"symbol": "BRK.B", "name": "Berkshire Hathaway Inc.",  "yf_ticker": "BRK-B"},
]

CATEGORIES = {
    "Currencies": CURRENCIES,
    "Commodities": COMMODITIES,
    "Metals": METALS,
    "US Stocks": US_STOCKS,
}

RSS_FEEDS = {
    "MarketWatch":       "http://feeds.marketwatch.com/marketwatch/topstories/",
    "Investing.com":     "https://www.investing.com/rss/news_25.rss",
    "CNBC Markets":      "https://www.cnbc.com/id/100003114/device/rss/rss.html",
    "Business Recorder": "https://www.brecorder.com/feeds/latest-news",
}

MACRO_KEYWORDS = [
    "fed", "fomc", "rate decision", "rate cut", "rate hike", "interest rate",
    "inflation", "cpi", "ppi", "jobs report", "nonfarm", "payrolls",
    "unemployment", "ecb", "boe", "boj", "opec", "gdp", "central bank",
    "treasury yields", "recession", "tariff",
]

POSITIVE_WORDS = ["rally", "rallies", "surge", "surges", "jump", "jumps", "gain",
                   "gains", "rise", "rises", "soar", "soars", "record high",
                   "beat", "beats", "upgrade", "upgraded", "strong", "optimism",
                   "boost", "rebound", "climbs", "advances"]
NEGATIVE_WORDS = ["plunge", "plunges", "crash", "slump", "slumps", "tumble",
                   "tumbles", "sinks", "sink", "fear", "fears", "recession",
                   "crisis", "sell-off", "selloff", "drop", "drops", "fall",
                   "falls", "decline", "declines", "warns", "warning", "downgrade",
                   "downgraded", "cuts forecast", "misses"]

AUTO_REFRESH_OPTIONS = {"Off": 0, "5 min": 5, "15 min": 15, "30 min": 30, "60 min": 60}
CACHE_TTL_SECONDS = 900  # 15 minutes

SESSIONS = [
    {"label": "Sydney",   "tz": "Australia/Sydney",   "open": 10.0, "close": 16.0},
    {"label": "Tokyo",    "tz": "Asia/Tokyo",          "open": 9.0,  "close": 15.0},
    {"label": "London",   "tz": "Europe/London",       "open": 8.0,  "close": 16.5},
    {"label": "New York", "tz": "America/New_York",    "open": 9.5,  "close": 16.0},
]

# ---------------------------------------------------------------------------
# DATA FETCHING
# ---------------------------------------------------------------------------
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def fetch_instrument_news(yf_ticker: str, max_items: int = 3):
    """Fetch recent headlines for a single Yahoo Finance ticker."""
    if yf is None:
        return {"status": "error", "items": [], "error": "yfinance is not installed"}
    try:
        raw = yf.Ticker(yf_ticker).news or []
        items = []
        for n in raw[:max_items]:
            content = n.get("content") if isinstance(n.get("content"), dict) else None
            if content:
                title = content.get("title", "")
                provider = content.get("provider") or {}
                publisher = provider.get("displayName", "") if isinstance(provider, dict) else ""
                canonical = content.get("canonicalUrl") or {}
                link = canonical.get("url", "") if isinstance(canonical, dict) else ""
                pub_date = content.get("pubDate", "")
                when = pub_date[:16].replace("T", " ") if pub_date else ""
            else:
                title = n.get("title", "")
                publisher = n.get("publisher", "")
                link = n.get("link", "")
                ts = n.get("providerPublishTime")
                when = (datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%b %d, %H:%M UTC")
                        if ts else "")
            if title:
                items.append({
                    "title": title.strip(),
                    "source": publisher or "Yahoo Finance",
                    "time": when,
                    "url": link or "#",
                })
        return {"status": "ok", "items": items, "error": None}
    except Exception as e:
        return {"status": "error", "items": [], "error": str(e)}


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def fetch_rss(url: str, max_items: int = 8):
    """Fetch and parse a single RSS feed."""
    try:
        resp = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
        feed = feedparser.parse(resp.content)
        items = []
        for e in feed.entries[:max_items]:
            items.append({
                "title": e.get("title", ""),
                "url": e.get("link", "#"),
                "published": e.get("published", "") or e.get("updated", ""),
            })
        return {"status": "ok", "items": items, "error": None}
    except Exception as e:
        return {"status": "error", "items": [], "error": str(e)}


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def fetch_all_headlines():
    """Aggregate all RSS feeds into one combined, source-tagged list."""
    combined = []
    errors = {}
    for source_name, url in RSS_FEEDS.items():
        result = fetch_rss(url)
        if result["status"] == "ok":
            for item in result["items"]:
                combined.append({**item, "source": source_name})
        else:
            errors[source_name] = result["error"]
    return {"items": combined, "errors": errors}


def is_macro_headline(title: str) -> bool:
    t = title.lower()
    return any(kw in t for kw in MACRO_KEYWORDS)


def keyword_sentiment(headlines):
    """Transparent fallback sentiment: simple keyword scoring, no AI involved."""
    text = " ".join(h["title"].lower() for h in headlines)
    pos = sum(text.count(w) for w in POSITIVE_WORDS)
    neg = sum(text.count(w) for w in NEGATIVE_WORDS)
    if pos == neg:
        return "Neutral"
    return "Bullish" if pos > neg else "Bearish"


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def ai_sentiment(symbol: str, name: str, headline_titles: tuple):
    """Claude-generated sentiment tag. Only called if ANTHROPIC_API_KEY is set."""
    if not headline_titles:
        return None
    try:
        client = anthropic.Anthropic()
        joined = "\n".join(f"- {t}" for t in headline_titles)
        resp = client.messages.create(
            model=SENTIMENT_MODEL,
            max_tokens=10,
            messages=[{
                "role": "user",
                "content": (
                    f"Instrument: {symbol} ({name})\nRecent headlines:\n{joined}\n\n"
                    "Based only on these headlines, reply with exactly one word: "
                    "Bullish, Bearish, or Neutral."
                ),
            }],
        )
        text = resp.content[0].text.strip()
        for label in ("Bullish", "Bearish", "Neutral"):
            if label.lower() in text.lower():
                return label
        return "Neutral"
    except Exception:
        return None


def get_sentiment(symbol, name, headlines):
    if not headlines:
        return None, None
    if HAS_ANTHROPIC:
        titles = tuple(h["title"] for h in headlines)
        label = ai_sentiment(symbol, name, titles)
        if label:
            return label, "AI"
    return keyword_sentiment(headlines), "heuristic"


# ---------------------------------------------------------------------------
# SESSION STATUS (no personal timezone — UTC + the four major trading hubs)
# ---------------------------------------------------------------------------
def session_status():
    rows = []
    for s in SESSIONS:
        now = datetime.now(ZoneInfo(s["tz"]))
        open_now = now.weekday() < 5 and s["open"] <= (now.hour + now.minute / 60) < s["close"]
        rows.append({"label": s["label"], "time": now.strftime("%H:%M"), "open": open_now})
    return rows


# ---------------------------------------------------------------------------
# STYLING
# ---------------------------------------------------------------------------
def inject_css():
    st.markdown("""
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@600&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500;600&display=swap" rel="stylesheet">
    <style>
      :root{
        --gold:#C9A24B; --gold-bright:#E4C578; --ivory:#F4EFE3;
        --slate:#8A93A6; --slate-dim:#5C6478;
        --emerald:#3FBF7F; --crimson:#E0655F; --amber:#E0A93F;
        --panel:#101a33; --panel2:#141f3d; --line: rgba(201,162,75,0.18);
      }
      .stApp{ background: #0B1226; }
      .meridian-title{ font-family:'Cormorant Garamond', serif; font-weight:600;
        font-size:38px; color:var(--ivory); letter-spacing:3px; margin-bottom:0;}
      .meridian-title span{ color:var(--gold); }
      .meridian-tag{ font-family:'IBM Plex Sans', sans-serif; font-size:13px;
        color:var(--slate); margin-top:2px; }
      .chip{ display:inline-flex; align-items:center; gap:7px; background:var(--panel);
        border:1px solid var(--line); border-radius:20px; padding:6px 14px;
        font-family:'IBM Plex Mono', monospace; font-size:12.5px; color:var(--slate);
        margin-right:8px; }
      .chip .dot{ width:7px; height:7px; border-radius:50%; background:var(--slate-dim); display:inline-block;}
      .chip.open .dot{ background:var(--emerald); }
      .chip .mkt{ color:var(--ivory); font-family:'IBM Plex Sans',sans-serif; font-weight:600; }
      .card{ background:var(--panel); border:1px solid var(--line); border-left:3px solid var(--gold);
        border-radius:10px; padding:14px 16px; margin-bottom:14px; }
      .ticker{ font-family:'IBM Plex Mono', monospace; font-size:16px; color:var(--gold-bright); }
      .iname{ font-size:12.5px; color:var(--slate); margin-bottom:8px; }
      .sentiment{ float:right; font-size:10px; font-weight:600; padding:3px 9px; border-radius:10px; }
      .sentiment.Bullish{ background:rgba(63,191,127,0.15); color:var(--emerald);}
      .sentiment.Bearish{ background:rgba(224,101,95,0.15); color:var(--crimson);}
      .sentiment.Neutral{ background:rgba(138,147,166,0.15); color:var(--slate);}
      .h-item{ display:block; padding:8px 10px; border-radius:6px; background:var(--panel2);
        margin-bottom:7px; text-decoration:none; }
      .h-title{ font-size:12.5px; color:var(--ivory); line-height:1.4; }
      .h-meta{ display:flex; justify-content:space-between; margin-top:4px;
        font-size:10.5px; color:var(--slate-dim); font-family:'IBM Plex Mono',monospace; }
      .empty-note{ font-size:12px; color:var(--slate-dim); font-style:italic; }
      .err-note{ font-size:11px; color:var(--crimson); font-family:'IBM Plex Mono',monospace; }
      .disclaimer{ font-size:11px; color:var(--slate-dim); line-height:1.6; }
    </style>
    """, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# RENDERING
# ---------------------------------------------------------------------------
def render_card(item):
    result = fetch_instrument_news(item["yf_ticker"])
    html_parts = [f'<div class="card">']
    if result["status"] == "error":
        html_parts.append(f'<span class="ticker">{item["symbol"]}</span>')
        html_parts.append(f'<div class="iname">{item["name"]}</div>')
        html_parts.append(f'<div class="err-note">Couldn\'t fetch: {result["error"]}</div>')
    else:
        headlines = result["items"]
        sentiment, method = get_sentiment(item["symbol"], item["name"], headlines)
        badge = f'<span class="sentiment {sentiment}">{sentiment} · {method}</span>' if sentiment else ""
        html_parts.append(badge)
        html_parts.append(f'<span class="ticker">{item["symbol"]}</span>')
        html_parts.append(f'<div class="iname">{item["name"]}</div>')
        if headlines:
            for h in headlines:
                html_parts.append(
                    f'<a class="h-item" href="{h["url"]}" target="_blank">'
                    f'<div class="h-title">{h["title"]}</div>'
                    f'<div class="h-meta"><span>{h["source"]}</span><span>{h["time"]}</span></div>'
                    f'</a>'
                )
        else:
            html_parts.append('<div class="empty-note">No fresh headlines right now.</div>')
    html_parts.append("</div>")
    st.markdown("".join(html_parts), unsafe_allow_html=True)


def render_category(items):
    cols = st.columns(4)
    for i, item in enumerate(items):
        with cols[i % 4]:
            render_card(item)


def render_headlines_panel():
    data = fetch_all_headlines()
    macro_only = st.checkbox("Macro & policy headlines only", value=False, key="macro_only")
    items = data["items"]
    if macro_only:
        items = [it for it in items if is_macro_headline(it["title"])]
    items = sorted(items, key=lambda x: x.get("published", ""), reverse=True)[:20]

    if data["errors"]:
        failed = ", ".join(data["errors"].keys())
        st.markdown(f'<div class="err-note">Some feeds failed to load: {failed}</div>', unsafe_allow_html=True)

    if not items:
        st.markdown('<div class="empty-note">No headlines loaded yet.</div>', unsafe_allow_html=True)
        return

    rows = []
    for it in items:
        rows.append(
            f'<a class="h-item" href="{it["url"]}" target="_blank">'
            f'<div class="h-title">{it["title"]}</div>'
            f'<div class="h-meta"><span>{it["source"]}</span><span>{it.get("published","")[:22]}</span></div>'
            f'</a>'
        )
    st.markdown("".join(rows), unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# APP
# ---------------------------------------------------------------------------
def main():
    st.set_page_config(page_title="Meridian — Market Intelligence Desk", layout="wide")
    inject_css()

    st.markdown(
        '<div class="meridian-title">MERIDIAN<span>.</span></div>'
        '<div class="meridian-tag">Live news &amp; macro intelligence — Currencies · Commodities · Metals · US Stocks</div>',
        unsafe_allow_html=True,
    )
    st.write("")

    # --- sidebar controls ---
    st.sidebar.markdown("### Controls")
    if st.sidebar.button("Refresh now"):
        st.cache_data.clear()
        st.rerun()

    interval_label = st.sidebar.selectbox("Auto-refresh", list(AUTO_REFRESH_OPTIONS.keys()), index=2)
    minutes = AUTO_REFRESH_OPTIONS[interval_label]
    if HAS_AUTOREFRESH and minutes > 0:
        st_autorefresh(interval=minutes * 60 * 1000, key="auto_refresh_timer")
    elif minutes > 0 and not HAS_AUTOREFRESH:
        st.sidebar.caption("Install `streamlit-autorefresh` to enable automatic refresh.")

    st.sidebar.markdown("---")
    st.sidebar.caption(f"Data caches for {CACHE_TTL_SECONDS // 60} min per instrument/feed.")
    st.sidebar.caption("AI sentiment: **on**" if HAS_ANTHROPIC else "AI sentiment: **off** (set ANTHROPIC_API_KEY to enable)")
    st.sidebar.caption(f"UTC now: {datetime.now(timezone.utc).strftime('%H:%M:%S')}")

    # --- session status strip ---
    chips = []
    for s in session_status():
        cls = "chip open" if s["open"] else "chip"
        chips.append(f'<span class="{cls}"><span class="dot"></span><span class="mkt">{s["label"]}</span>{s["time"]}</span>')
    st.markdown("".join(chips), unsafe_allow_html=True)
    st.write("")

    # --- market headlines / macro watch ---
    with st.expander("📰 Market Headlines & Macro Watch", expanded=True):
        render_headlines_panel()

    st.write("")

    # --- instrument tabs ---
    tabs = st.tabs(list(CATEGORIES.keys()))
    for tab, (label, items) in zip(tabs, CATEGORIES.items()):
        with tab:
            render_category(items)

    st.markdown("---")
    st.markdown(
        '<div class="disclaimer">Headlines are pulled live from Yahoo Finance (which aggregates wire content '
        'including Bloomberg, Reuters, AP and others) plus MarketWatch, CNBC, Investing.com and Business '
        'Recorder RSS feeds. Sentiment tags are either Claude-generated (if ANTHROPIC_API_KEY is set) or a '
        'transparent keyword heuristic — never a black box. This is not financial advice; verify anything '
        'material against a primary source before acting on it.</div>',
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
