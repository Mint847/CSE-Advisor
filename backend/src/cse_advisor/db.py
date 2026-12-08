"""Database models (SQLite by default; Postgres-ready through SQLAlchemy)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text,
    UniqueConstraint, create_engine, event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import database_url


class Base(DeclarativeBase):
    pass


class Security(Base):
    __tablename__ = "securities"
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)      # e.g. JKH.N0000
    cse_id: Mapped[int] = mapped_column(Integer)                           # id used by chart API
    security_id: Mapped[int | None] = mapped_column(Integer)               # id used by financials API
    name: Mapped[str] = mapped_column(String(200))
    shares_issued: Mapped[float | None] = mapped_column(Float)
    beta_aspi: Mapped[float | None] = mapped_column(Float)
    beta_spsl: Mapped[float | None] = mapped_column(Float)
    logo_path: Mapped[str | None] = mapped_column(String(300))
    isin: Mapped[str | None] = mapped_column(String(20))
    info: Mapped[dict[str, Any] | None] = mapped_column(JSON)              # latest raw company summary
    sector: Mapped[str | None] = mapped_column(String(10), nullable=True)  # S&P/CSE sector code, set by the user
    updated_at: Mapped[datetime | None] = mapped_column(DateTime)


LOCAL_UID = "local"          # owner of the data when sign-in is off (and of everything made before sign-in existed)


class WatchlistItem(Base):
    """One stock on one account's watchlist."""
    __tablename__ = "watchlist"
    __table_args__ = (UniqueConstraint("user_id", "symbol"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True, default=LOCAL_UID)
    symbol: Mapped[str] = mapped_column(ForeignKey("securities.symbol"), index=True)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    notes: Mapped[str | None] = mapped_column(Text)


class WatchlistGroup(Base):
    """A named list ("Watchlist 1", "Swing ideas"...) on an account's home page. The `watchlist` table above is the set
    of stocks the account tracks (what the evening job fetches and analyses); every tracked stock is on at least one
    list, and a stock can be on several."""
    __tablename__ = "watchlist_groups"
    __table_args__ = (UniqueConstraint("user_id", "name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True, default=LOCAL_UID)
    name: Mapped[str] = mapped_column(String(40))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class WatchlistGroupItem(Base):
    __tablename__ = "watchlist_group_items"
    group_id: Mapped[int] = mapped_column(ForeignKey("watchlist_groups.id", ondelete="CASCADE"), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PriceDaily(Base):
    __tablename__ = "prices_daily"
    __table_args__ = (UniqueConstraint("symbol", "date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float, default=0)
    turnover: Mapped[float | None] = mapped_column(Float)
    trades: Mapped[int | None] = mapped_column(Integer)
    crossing_volume: Mapped[float | None] = mapped_column(Float)
    open_estimated: Mapped[bool] = mapped_column(Boolean, default=False)   # backfilled history has no open
    # eod (trade summary) | history (cse.lk 1y chart) | import | import_adj (CSV) | tv_adj (TradingView daily,
    # already adjusted by TradingView for rights / bonus / splits; only stored for days before cse.lk's history)
    source: Mapped[str] = mapped_column(String(20), default="eod")
    # TradingView's (adjusted) close for days that also have a cse.lk bar: used to stitch the older tv_adj
    # rows onto the app's own adjusted series without a jump at the seam
    tv_close: Mapped[float | None] = mapped_column(Float, nullable=True)


class MarketDaily(Base):
    __tablename__ = "market_daily"
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    aspi: Mapped[float | None] = mapped_column(Float)
    spsl20: Mapped[float | None] = mapped_column(Float)
    turnover: Mapped[float | None] = mapped_column(Float)
    share_volume: Mapped[float | None] = mapped_column(Float)
    trades: Mapped[int | None] = mapped_column(Integer)
    advancers: Mapped[int | None] = mapped_column(Integer)
    decliners: Mapped[int | None] = mapped_column(Integer)
    # from dailyMarketSummery (shown only, not scored)
    foreign_buy: Mapped[float | None] = mapped_column(Float, nullable=True)
    foreign_sell: Mapped[float | None] = mapped_column(Float, nullable=True)
    foreign_trades: Mapped[int | None] = mapped_column(Integer, nullable=True)
    per: Mapped[float | None] = mapped_column(Float, nullable=True)
    pbv: Mapped[float | None] = mapped_column(Float, nullable=True)
    dy: Mapped[float | None] = mapped_column(Float, nullable=True)
    market_cap: Mapped[float | None] = mapped_column(Float, nullable=True)


class PriceIntraday(Base):
    """Intraday bars. cse.lk trades are stored as 1m bars (source 'cse'); TradingView bars at their own
    interval (source 'tv'). `ts` is the bar's start in Colombo wall time (naive)."""
    __tablename__ = "prices_intraday"
    __table_args__ = (UniqueConstraint("symbol", "interval", "ts", "source"),)       # cse and tv both hold 1m bars
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    interval: Mapped[str] = mapped_column(String(4))                     # 1m | 5m | 15m | 1h | 4h
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float, default=0)
    trades: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(4))                       # cse | tv


class SectorDaily(Base):
    """S&P/CSE sector index values recorded each evening from allSectors (history builds from first run)."""
    __tablename__ = "sector_daily"
    __table_args__ = (UniqueConstraint("code", "date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(10), index=True)            # e.g. EGY
    date: Mapped[date] = mapped_column(Date, index=True)
    name: Mapped[str] = mapped_column(String(120))
    index_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    change: Mapped[float | None] = mapped_column(Float, nullable=True)
    change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    turnover: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    trades: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Announcement(Base):
    __tablename__ = "announcements"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)             # CSE announcementId
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    date: Mapped[datetime | None] = mapped_column(DateTime)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str | None] = mapped_column(Text)
    file_path: Mapped[str | None] = mapped_column(String(300))
    category: Mapped[str | None] = mapped_column(String(60))               # our classification
    sentiment: Mapped[float | None] = mapped_column(Float)
    materiality: Mapped[int | None] = mapped_column(Integer)
    notified: Mapped[bool] = mapped_column(Boolean, default=False)
    # from the announcement's detail record: the attachment's file name (the real subject of a generic
    # 'Corporate Disclosure'), and typed facts (dividend per share and XD date, director trades, AGM date)
    attachment: Mapped[str | None] = mapped_column(String(300), nullable=True)
    event: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class Headline(Base):
    """News headlines from free RSS feeds (Sri Lankan papers, CBSL, Google News searches), matched to tracked stocks.
    Only the title, link, date and the feed's short summary are kept; articles are linked, never copied."""
    __tablename__ = "headlines"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)          # hash of the link
    source: Mapped[str] = mapped_column(String(40))                        # the feed (Daily FT, Google News...)
    title: Mapped[str] = mapped_column(String(400))
    link: Mapped[str] = mapped_column(String(600))
    published: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    symbols: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)  # stocks the headline is about (primary)
    tone: Mapped[float | None] = mapped_column(Float, nullable=True)        # keyword tone -1..1
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    kind: Mapped[str | None] = mapped_column(String(10), nullable=True)     # company | macro | global
    outlet: Mapped[str | None] = mapped_column(String(80), nullable=True)   # the publisher (for Google News items)
    cluster: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)   # same story, several outlets
    llm: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)  # Claude's reading (news_llm.py)


class MacroDaily(Base):
    """Daily closes of world series (Brent, Nasdaq-100, S&P 500, USD/LKR, gold, Nifty) from TradingView. Shown and
    studied (macro_study.py); no engine score uses them."""
    __tablename__ = "macro_daily"
    __table_args__ = (UniqueConstraint("code", "date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(12), index=True)                # brent | ndx | spx | usdlkr | gold | nifty
    date: Mapped[date] = mapped_column(Date, index=True)                     # the series' own session date
    close: Mapped[float] = mapped_column(Float)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # monthly drivers: when the app first saw the figure (UTC)


class FinancialReport(Base):
    __tablename__ = "financial_reports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)             # CSE report id
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(20))                          # annual | quarterly
    title: Mapped[str] = mapped_column(String(300))
    period_date: Mapped[datetime | None] = mapped_column(DateTime)
    uploaded: Mapped[datetime | None] = mapped_column(DateTime)
    path: Mapped[str] = mapped_column(String(300))
    # the earnings reader's result for this statement: verified | unverified | no_eps | unreadable | skipped (None = not read)
    eps_status: Mapped[str | None] = mapped_column(String(12), nullable=True)
    # the cash flow reader's result (cashflow_data.read_report): verified | unverified | none | unreadable | skipped (None = not read)
    cf_status: Mapped[str | None] = mapped_column(String(12), nullable=True)
    # when this statement was read again for its comparative column (restated figures), loans / deposits and borrowings
    # (2 Dec 2026): statements read before then are re-read once, newest first, within the nightly budget
    cf_rev: Mapped[int | None] = mapped_column(Integer, nullable=True)


class EarningsQuarter(Base):
    """Quarterly EPS (and profit, revenue) for every listed company, used by the earnings card, the results alerts and the
    Results page. Kept apart from `fundamentals` so the engines' scores do not change. Sources: 'tv' (TradingView's
    quarterly history, refreshed daily), 'pdf' (read from the statement the moment it is posted, anchored on that
    history), 'manual' (typed in; never overwritten)."""
    __tablename__ = "earnings_quarters"
    __table_args__ = (UniqueConstraint("symbol", "period_end"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    period_end: Mapped[date] = mapped_column(Date)
    eps: Mapped[float | None] = mapped_column(Float)
    net_income: Mapped[float | None] = mapped_column(Float)
    revenue: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(12), default="verified")     # verified | unverified (never graded)
    report_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)   # when the statement went up on cse.lk
    check: Mapped[str | None] = mapped_column(String(300), nullable=True)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # net assets (book value) per share as at this quarter end: 'pdf' = printed in the statement, 'tv' = TradingView
    nav_per_share: Mapped[float | None] = mapped_column(Float, nullable=True)
    nav_source: Mapped[str | None] = mapped_column(String(10), nullable=True)


class EarningsCompany(Base):
    """Per listed company: name, shares in issue and how far TradingView's quarterly history reaches."""
    __tablename__ = "earnings_companies"
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    shares: Mapped[float | None] = mapped_column(Float, nullable=True)
    tv_latest: Mapped[date | None] = mapped_column(Date, nullable=True)
    reports_listed: Mapped[bool] = mapped_column(Boolean, default=False)    # its cse.lk statement list was stored once
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # TradingView's latest-quarter ratios (display only; they lag a new statement by 1-3 days), as at `ratios_at`
    debt_to_equity: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    cfo_ttm: Mapped[float | None] = mapped_column(Float, nullable=True)           # operating cash flow, last 12 months (LKR)
    net_income_ttm: Mapped[float | None] = mapped_column(Float, nullable=True)    # LKR
    ratios_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    net_margin_ttm: Mapped[float | None] = mapped_column(Float, nullable=True)    # percent
    # TradingView's latest balance-sheet / cash-flow / rate figures for the intrinsic value (analysis/intrinsic.py), as at
    # `ratios_at`: total_debt, cash, net_debt, total_equity, oper_income_ttm, ebitda_ttm, interest_rate (% on debt),
    # beta_1y, beta_5y, payout_ttm, roe_fy, fy_end (ISO), fy (year), enterprise_value. Display only.
    tv_fin: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class CashFlow(Base):
    """The three cash flows (operating, investing, financing) plus capex and free cash flow, per company and period.

    period_type: 'Q' (one quarter), 'YTD' (as printed: the financial year to date, `months` long), 'FY' (a full financial
    year), 'TTM' (last twelve months, TradingView's). Amounts in LKR; outflows negative, as printed. Sources: 'pdf' (read
    from the interim statement's cash flow page), 'tv' (TradingView), 'manual'; 'derived' = a quarter worked out as this
    year-to-date minus the last. `status`: verified (the three add up to the printed change in cash, and/or TradingView
    agrees) | unverified | mismatch (the statement and TradingView disagree by more than 15%: both kept in `detail`)."""
    __tablename__ = "cash_flows"
    __table_args__ = (UniqueConstraint("symbol", "period_end", "period_type"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    period_end: Mapped[date] = mapped_column(Date)
    period_type: Mapped[str] = mapped_column(String(4))
    months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cfo: Mapped[float | None] = mapped_column(Float, nullable=True)
    cfi: Mapped[float | None] = mapped_column(Float, nullable=True)
    cff: Mapped[float | None] = mapped_column(Float, nullable=True)
    capex: Mapped[float | None] = mapped_column(Float, nullable=True)            # negative (cash paid for property, plant, intangibles)
    fcf: Mapped[float | None] = mapped_column(Float, nullable=True)              # cfo + capex
    dividends_paid: Mapped[float | None] = mapped_column(Float, nullable=True)   # negative, to the parent's shareholders
    net_change: Mapped[float | None] = mapped_column(Float, nullable=True)       # printed net increase / (decrease) in cash
    borrowing_raised: Mapped[float | None] = mapped_column(Float, nullable=True) # new loans / debentures / debt issued (financing inflows)
    cash_end: Mapped[float | None] = mapped_column(Float, nullable=True)         # cash and cash equivalents at the end (a balance, not a flow)
    source: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(12), default="unverified")
    entity: Mapped[str | None] = mapped_column(String(10), nullable=True)        # 'Group' | 'Company' (which column was read)
    report_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    check: Mapped[str | None] = mapped_column(String(300), nullable=True)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BankFigure(Base):
    """A bank's or finance company's customer loans and deposits on one balance-sheet date, read from the statement of
    financial position in its interim statement (analysis/bank_parser.py; TradingView has none for CSE banks). Display
    only. Loans include leases and hire purchase for finance companies. Amounts in LKR."""
    __tablename__ = "bank_figures"
    __table_args__ = (UniqueConstraint("symbol", "period_end"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    period_end: Mapped[date] = mapped_column(Date)
    loans: Mapped[float | None] = mapped_column(Float, nullable=True)
    deposits: Mapped[float | None] = mapped_column(Float, nullable=True)
    entity: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source: Mapped[str] = mapped_column(String(10), default="pdf")            # pdf = this date's own statement; pdf_prior = a later one's comparative
    report_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AnnualFigure(Base):
    """TradingView's yearly history (up to 20 financial years) per listed company: the long record the intrinsic value
    leans on (free cash flow, profit, revenue, EBITDA, debt, dividends). `fy_end` is the financial year's last day."""
    __tablename__ = "annual_figures"
    __table_args__ = (UniqueConstraint("symbol", "fy_end"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    fy_end: Mapped[date] = mapped_column(Date)
    revenue: Mapped[float | None] = mapped_column(Float, nullable=True)
    gross_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    ebitda: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_income: Mapped[float | None] = mapped_column(Float, nullable=True)
    eps: Mapped[float | None] = mapped_column(Float, nullable=True)
    fcf: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_debt: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_assets: Mapped[float | None] = mapped_column(Float, nullable=True)
    dps: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(10), default="tv")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class LevelBook(Base):
    """Each watched stock's levels that can break (breakouts/levels.py), rebuilt each evening: chart-pattern lines, SMC swing
    highs / lows (daily and weekly), support / resistance, 52-week high / low, trendlines; with the ATR, the 20-day average
    volume and the volume-by-time-of-day profile the live watcher measures a break against."""
    __tablename__ = "level_book"
    symbol: Mapped[str] = mapped_column(String(40), primary_key=True)
    market: Mapped[str] = mapped_column(String(4), default="cse")            # cse | glb
    date: Mapped[date] = mapped_column(Date)                                 # the last daily bar it was built from
    close: Mapped[float | None] = mapped_column(Float, nullable=True)
    atr: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_vol: Mapped[float | None] = mapped_column(Float, nullable=True)      # 20-session average volume
    source: Mapped[str | None] = mapped_column(String(10), nullable=True)    # yours | liquid | glb
    levels: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    profile: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)    # cumulative share of a day's volume by 5-min slot
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BreakoutEvent(Base):
    """One stage of one level breaking on one day (breakouts/live.py, eod.py): setup (heads-up), break, confirmed, fake-out,
    failed. Kept for the alert's track record (r1 / r5 / r20 against the ASPI, filled in later)."""
    __tablename__ = "breakout_events"
    __table_args__ = (UniqueConstraint("symbol", "level_id", "stage", "day"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(40), index=True)
    market: Mapped[str] = mapped_column(String(4), default="cse")
    level_id: Mapped[str] = mapped_column(String(40))
    stage: Mapped[str] = mapped_column(String(12))                           # setup | break | break_novol | confirmed | weak | fakeout | failed
    direction: Mapped[str] = mapped_column(String(4))                        # up | down
    scenario: Mapped[str] = mapped_column(String(12))                        # pattern | smc | level | trendline
    kind: Mapped[str] = mapped_column(String(30))                            # bull_flag, bos, choch, resistance, high_52w ...
    name: Mapped[str] = mapped_column(String(160))
    level: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)
    rvol: Mapped[float | None] = mapped_column(Float, nullable=True)         # volume against normal for this time of day
    volume_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    priority: Mapped[str] = mapped_column(String(6), default="normal")       # high | normal
    day: Mapped[date] = mapped_column(Date, index=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    r1: Mapped[float | None] = mapped_column(Float, nullable=True)           # move after 1 / 5 / 20 sessions (signed in the
    r5: Mapped[float | None] = mapped_column(Float, nullable=True)           # break's direction) against the ASPI
    r20: Mapped[float | None] = mapped_column(Float, nullable=True)
    data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class BreakoutBar(Base):
    """Daily bars (with highs and lows) from TradingView for the liquid stocks nobody tracks: the CSE's closing data
    (market_closes) has no high or low, which the pattern and swing detectors need. Kept apart from prices_daily so these
    stocks do not count as tracked."""
    __tablename__ = "breakout_bars"
    __table_args__ = (UniqueConstraint("symbol", "date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    date: Mapped[date] = mapped_column(Date)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float, default=0.0)


class IntrinsicValue(Base):
    """Nightly snapshot of each listed company's intrinsic value and cash flow reading (display; the screener's columns and
    the value study read it). Per-share values in LKR."""
    __tablename__ = "intrinsic_values"
    __table_args__ = (UniqueConstraint("symbol", "date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    base: Mapped[float | None] = mapped_column(Float, nullable=True)
    bear: Mapped[float | None] = mapped_column(Float, nullable=True)
    bull: Mapped[float | None] = mapped_column(Float, nullable=True)
    mos: Mapped[float | None] = mapped_column(Float, nullable=True)              # base / price - 1
    model: Mapped[str | None] = mapped_column(String(20), nullable=True)
    profile: Mapped[str | None] = mapped_column(String(20), nullable=True)
    grade: Mapped[str | None] = mapped_column(String(2), nullable=True)
    stage: Mapped[str | None] = mapped_column(String(14), nullable=True)         # cash flow life-cycle stage
    fcf_yield: Mapped[float | None] = mapped_column(Float, nullable=True)        # percent
    implied_growth: Mapped[float | None] = mapped_column(Float, nullable=True)   # percent a year the price assumes
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class MarketClose(Base):
    """Every listed security's daily close and volume (cse.lk trade summary), tracked or not: the price before and after
    each company's results. Separate from `prices_daily` so untracked stocks don't show up as one-day histories."""
    __tablename__ = "market_closes"
    __table_args__ = (UniqueConstraint("symbol", "date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float | None] = mapped_column(Float)
    turnover: Mapped[float | None] = mapped_column(Float)
    open: Mapped[float | None] = mapped_column(Float, nullable=True)
    # crossings (negotiated block trades) that day, from the trade summary: shares and number of trades (FLOW page)
    crossing_volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    crossing_trades: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # cse: the day's trade summary (as traded) | tv: TradingView's daily bar (adjusted for splits / rights / bonus)
    source: Mapped[str | None] = mapped_column(String(4), nullable=True, default="cse")


class Fundamental(Base):
    """Key figures for one reporting period (entered manually or extracted from PDFs)."""
    __tablename__ = "fundamentals"
    __table_args__ = (UniqueConstraint("symbol", "period_end", "period_type"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    period_end: Mapped[date] = mapped_column(Date)
    period_type: Mapped[str] = mapped_column(String(4))                    # Q (quarter) | FY
    revenue: Mapped[float | None] = mapped_column(Float)
    gross_profit: Mapped[float | None] = mapped_column(Float)
    operating_profit: Mapped[float | None] = mapped_column(Float)
    net_profit: Mapped[float | None] = mapped_column(Float)                # attributable to equity holders
    eps: Mapped[float | None] = mapped_column(Float)
    total_assets: Mapped[float | None] = mapped_column(Float)
    total_liabilities: Mapped[float | None] = mapped_column(Float)
    total_equity: Mapped[float | None] = mapped_column(Float)
    current_assets: Mapped[float | None] = mapped_column(Float)
    current_liabilities: Mapped[float | None] = mapped_column(Float)
    total_debt: Mapped[float | None] = mapped_column(Float)
    finance_cost: Mapped[float | None] = mapped_column(Float)
    operating_cash_flow: Mapped[float | None] = mapped_column(Float)
    dividend_per_share: Mapped[float | None] = mapped_column(Float)
    shares_outstanding: Mapped[float | None] = mapped_column(Float)
    one_off_income: Mapped[float | None] = mapped_column(Float)            # fair-value gains, bargain-purchase gains, etc.
    source: Mapped[str] = mapped_column(String(20), default="manual")      # manual | pdf | pdf_prior (comparative column)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)     # True rows are shown but not used in scores
    report_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # FinancialReport the figures came from
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)   # evidence lines, checks, column used


class CorporateAction(Base):
    """Rights issues, bonus/scrip issues and share splits, used to back-adjust price history."""
    __tablename__ = "corporate_actions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(20))                          # rights | bonus | split
    ex_date: Mapped[date | None] = mapped_column(Date)                     # XR / XD / first adjusted day
    ratio_new: Mapped[float | None] = mapped_column(Float)                 # new shares ...
    ratio_old: Mapped[float | None] = mapped_column(Float)                 # ... for every N held
    price: Mapped[float | None] = mapped_column(Float)                     # rights subscription price
    listing_date: Mapped[date | None] = mapped_column(Date)                # new shares listed / credited
    trading_date: Mapped[date | None] = mapped_column(Date)                # rights entitlements start trading
    announcement_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    manual: Mapped[bool] = mapped_column(Boolean, default=False)           # user entered / confirmed
    ignore: Mapped[bool] = mapped_column(Boolean, default=False)


class PushSub(Base):
    """One phone or browser that accepted notifications (Web Push; the iPhone home-screen app). notify.py sends to it."""
    __tablename__ = "push_subs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    endpoint: Mapped[str] = mapped_column(String(600), unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    origin: Mapped[str | None] = mapped_column(String(200), nullable=True)     # the app's address when it subscribed (the VAPID "sub")
    device: Mapped[str | None] = mapped_column(String(200), nullable=True)     # user agent, to tell devices apart
    created: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_ok: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fails: Mapped[int] = mapped_column(Integer, default=0)


class LlmUsage(Base):
    """One Claude API call: tokens and its cost in USD, so the monthly spending cap (settings llm.monthly_cap_usd) holds."""
    __tablename__ = "llm_usage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    user_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    purpose: Mapped[str] = mapped_column(String(20))                         # ask | brief | news
    model: Mapped[str] = mapped_column(String(40))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_read: Mapped[int] = mapped_column(Integer, default=0)
    cache_write: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)


class Brief(Base):
    """The morning brief for one day (brief.py): the figures it was built from, and Claude's summary when AI is on."""
    __tablename__ = "briefs"
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    built_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    ai_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_note: Mapped[str | None] = mapped_column(String(200), nullable=True)  # why there is no AI summary (off, cap reached, error)


class CorpEvent(Base):
    """A corporate action announced on the CSE, for every listed company (dividends.py: cse.lk's market-wide list each
    night, and a one-time backfill from each company's own list): cash and scrip dividends, director dealings, rights,
    sub-divisions, capitalisations. One row per announcement and listed security (a voting and a non-voting share each
    get their own row). `event` holds the typed facts (analysis.news.parse_typed)."""
    __tablename__ = "corp_events"
    __table_args__ = (UniqueConstraint("announcement_id", "symbol"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    announcement_id: Mapped[int] = mapped_column(Integer, index=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    category: Mapped[str] = mapped_column(String(120))                     # the CSE's own category
    kind: Mapped[str] = mapped_column(String(30), index=True)              # cash_dividend | scrip_dividend | dealing | rights | ...
    announced: Mapped[date | None] = mapped_column(Date, nullable=True)
    xd: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    payment: Mapped[date | None] = mapped_column(Date, nullable=True)
    dps: Mapped[float | None] = mapped_column(Float, nullable=True)         # cash dividend per share (LKR)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)  # "First interim 2026/27"
    event: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DividendReceipt(Base):
    """One account's note on a dividend in its ledger (PORT income): received or not, and the amount if it differed."""
    __tablename__ = "dividend_receipts"
    __table_args__ = (UniqueConstraint("user_id", "symbol", "xd"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    symbol: Mapped[str] = mapped_column(String(20))
    xd: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(15))                        # received | not_received
    amount: Mapped[float | None] = mapped_column(Float, nullable=True)      # net LKR actually received, when it differed
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)


class CashMove(Base):
    """Money put into or taken out of one account's share trading (PORT cash balance; optional)."""
    __tablename__ = "cash_moves"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    date: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(12))                          # deposit | withdrawal
    amount: Mapped[float] = mapped_column(Float)                           # LKR, always positive
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)


class Analysis(Base):
    """Output of the EOD analysis for one stock on one date."""
    __tablename__ = "analysis"
    __table_args__ = (UniqueConstraint("symbol", "date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    verdict: Mapped[str] = mapped_column(String(10))
    score: Mapped[float] = mapped_column(Float)                    # Classic engine
    verdict_analyst: Mapped[str | None] = mapped_column(String(10), nullable=True)
    score_analyst: Mapped[float | None] = mapped_column(Float, nullable=True)
    verdict_smc: Mapped[str | None] = mapped_column(String(10), nullable=True)
    score_smc: Mapped[float | None] = mapped_column(Float, nullable=True)
    patterns: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    levels: Mapped[dict[str, Any]] = mapped_column(JSON)
    liquidity: Mapped[dict[str, Any]] = mapped_column(JSON)
    trend: Mapped[dict[str, Any]] = mapped_column(JSON)
    fundamentals: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    recommendation: Mapped[dict[str, Any]] = mapped_column(JSON)


class Position(Base):
    __tablename__ = "positions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True, default=LOCAL_UID)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    entry_date: Mapped[date] = mapped_column(Date)
    entry_price: Mapped[float] = mapped_column(Float)
    quantity: Mapped[int] = mapped_column(Integer)
    stop: Mapped[float | None] = mapped_column(Float)
    target: Mapped[float | None] = mapped_column(Float)
    closed: Mapped[bool] = mapped_column(Boolean, default=False)
    exit_date: Mapped[date | None] = mapped_column(Date)
    exit_price: Mapped[float | None] = mapped_column(Float)
    notes: Mapped[str | None] = mapped_column(Text)


class ScreenerRun(Base):
    """One evening's ranking of the liquid CSE stocks (screener.py): the rows, and how they were made."""
    __tablename__ = "screener_runs"
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    rows: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    meta: Mapped[dict[str, Any]] = mapped_column(JSON)


class JournalEntry(Base):
    """Forward-test journal: one engine's call on one evening, scored later by what the price actually did.
    Recorded for every BUY and WATCH call with a plan, never edited afterwards except for `outcome`."""
    __tablename__ = "journal"
    __table_args__ = (UniqueConstraint("symbol", "date", "engine"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)                   # the session the call was made after
    engine: Mapped[str] = mapped_column(String(10))                        # original | analyst | smc
    verdict: Mapped[str] = mapped_column(String(10))
    setup: Mapped[str | None] = mapped_column(String(40), nullable=True)
    triggered: Mapped[bool] = mapped_column(Boolean, default=False)
    close: Mapped[float] = mapped_column(Float)
    plan: Mapped[dict[str, Any]] = mapped_column(JSON)                     # zl, zh, ideal, trigger, stop, t1, t2, rr
    rule: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)   # trend / near-high / relative-strength flags that day
    outcome: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    scored_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # what was known that evening but not used by the engines (headline tone, world markets), so it can be tested later
    context: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class Preference(Base):
    """Key/value app state shared by everyone (screener universe, corporate-action notices seen, Telegram owner...).
    Each account's own display choices are in UserPref."""
    __tablename__ = "preferences"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


class UserPref(Base):
    """One account's display preferences (pattern layers, catalog toggles...), key/value."""
    __tablename__ = "user_prefs"
    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


class UserAccount(Base):
    """An account's profile, created on its first sign-in and never overwritten with defaults (only empty fields are
    filled). Sign-in itself (passwords, Google) lives in Firebase; nothing secret is stored here."""
    __tablename__ = "users"
    uid: Mapped[str] = mapped_column(String(128), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), default="")
    first_name: Mapped[str] = mapped_column(String(100), default="")
    last_name: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_updated: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ListedMeta(Base):
    """What kind of company each listed security is (TradingView's sector and industry, and its market cap), for every
    stock the CSE lists, tracked or not. Display only: the engines use Security.sector (the S&P/CSE index code) instead."""
    __tablename__ = "listed_meta"
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    sector: Mapped[str | None] = mapped_column(String(60), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(100), nullable=True)
    market_cap: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# ---------------------------------------------------------------- world stocks (globalstocks.py): shared data, like CSE prices
class GlobalStock(Base):
    """A stock on another exchange that the app follows (NVIDIA, SK Hynix...): TradingView's EXCHANGE:TICKER id."""
    __tablename__ = "global_stocks"
    symbol: Mapped[str] = mapped_column(String(40), primary_key=True)        # e.g. NASDAQ:NVDA, KRX:000660
    name: Mapped[str] = mapped_column(String(200))
    group: Mapped[str] = mapped_column(String(60), default="Other")          # "AI & chips", "Big tech" ...
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list)           # names news uses: Nvidia, Jensen Huang
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GlobalPrice(Base):
    """Daily bars in the exchange's own time and currency (TradingView; splits are already adjusted)."""
    __tablename__ = "global_prices"
    __table_args__ = (UniqueConstraint("symbol", "date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(40), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float, default=0)


class GlobalAnalysis(Base):
    """The three engines on a world stock's daily bars, one row per session (untested outside the CSE)."""
    __tablename__ = "global_analysis"
    __table_args__ = (UniqueConstraint("symbol", "date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(40), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    verdict: Mapped[str] = mapped_column(String(10))
    score: Mapped[float] = mapped_column(Float)
    verdict_analyst: Mapped[str | None] = mapped_column(String(10), nullable=True)
    score_analyst: Mapped[float | None] = mapped_column(Float, nullable=True)
    verdict_smc: Mapped[str | None] = mapped_column(String(10), nullable=True)
    score_smc: Mapped[float | None] = mapped_column(Float, nullable=True)
    result: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GlobalMove(Base):
    """A session on which a world stock moved more than global_stocks.move_pct; news_checked once the headlines
    around it have been searched for."""
    __tablename__ = "global_moves"
    symbol: Mapped[str] = mapped_column(String(40), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    pct: Mapped[float] = mapped_column(Float)
    news_checked: Mapped[bool] = mapped_column(Boolean, default=False)


class GlobalHeadline(Base):
    """A headline about a world stock (Google News, titles and links only). Kept apart from the CSE headlines so the
    two matchers never overwrite each other's tags. `move_date` is set when it was found by searching around a big move."""
    __tablename__ = "global_headlines"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)           # hash of the link
    symbol: Mapped[str] = mapped_column(String(40), primary_key=True)
    title: Mapped[str] = mapped_column(String(400))
    link: Mapped[str] = mapped_column(String(600))
    outlet: Mapped[str | None] = mapped_column(String(80), nullable=True)
    published: Mapped[datetime | None] = mapped_column(DateTime, index=True, nullable=True)   # Colombo wall time
    tone: Mapped[float | None] = mapped_column(Float, nullable=True)
    move_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GlobalEarnings(Base):
    """A world stock's quarter (world_earnings.py). Kept apart from earnings_quarters so the CSE's sector medians, the
    results study and the CSE screens never see a world stock. eps / revenue / net_income are TradingView's history (the
    company's reporting currency); the *_actual / *_estimate pair is the reported figure against analysts' consensus as the
    data provider compares them (often adjusted EPS; US dollars for non-US stocks: est_currency). sec_eps: the same quarter's
    diluted EPS as filed with the SEC, when it confirms."""
    __tablename__ = "global_earnings"
    symbol: Mapped[str] = mapped_column(String(40), primary_key=True)
    period_end: Mapped[date] = mapped_column(Date, primary_key=True)
    eps: Mapped[float | None] = mapped_column(Float, nullable=True)
    revenue: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_income: Mapped[float | None] = mapped_column(Float, nullable=True)
    eps_actual: Mapped[float | None] = mapped_column(Float, nullable=True)
    eps_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    revenue_actual: Mapped[float | None] = mapped_column(Float, nullable=True)
    revenue_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    est_currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    reported_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)        # UTC
    report_time: Mapped[str | None] = mapped_column(String(8), nullable=True)            # bmo | amc | None
    sec_eps: Mapped[float | None] = mapped_column(Float, nullable=True)
    sec_form: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="tv")                         # tv | finnhub
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GlobalFundamentals(Base):
    """A world stock's latest TradingView figures (the scanner row as it came) and its next report date."""
    __tablename__ = "global_fundamentals"
    symbol: Mapped[str] = mapped_column(String(40), primary_key=True)
    tv: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    next_date: Mapped[date | None] = mapped_column(Date, nullable=True)                   # the exchange's own date
    next_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)             # UTC, when the time is known
    next_time: Mapped[str | None] = mapped_column(String(8), nullable=True)               # bmo | amc | None (not announced)
    next_eps_est: Mapped[float | None] = mapped_column(Float, nullable=True)
    next_rev_est: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_release: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)        # UTC
    cik: Mapped[int | None] = mapped_column(Integer, nullable=True)                       # SEC id, US filers only
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class IpoEvent(Base):
    """An IPO the app follows (ipo_watch.py): from Finnhub's IPO calendar, SEC filings found for a watched name, or both.
    `alerted` lists the stages already announced (filed, range, week, priced, trading), so each is said once."""
    __tablename__ = "ipo_events"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)                        # cik:<n> or name:<normalised name>
    name: Mapped[str] = mapped_column(String(200))
    symbol: Mapped[str | None] = mapped_column(String(20), nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(20), nullable=True)
    cik: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="filed")                      # filed | expected | priced | trading | withdrawn
    ipo_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    price_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)                     # the final IPO price
    shares: Mapped[float | None] = mapped_column(Float, nullable=True)
    deal_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    first_filed: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_filing: Mapped[str | None] = mapped_column(String(40), nullable=True)            # newest SEC form seen (S-1/A, 424B4...)
    last_filing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    first_open: Mapped[float | None] = mapped_column(Float, nullable=True)
    first_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    watched: Mapped[bool] = mapped_column(Boolean, default=False)                         # matches a name on the IPO watch list
    alerted: Mapped[list[str]] = mapped_column(JSON, default=list)
    sources: Mapped[list[str]] = mapped_column(JSON, default=list)
    glb_symbol: Mapped[str | None] = mapped_column(String(40), nullable=True)             # added to the GLB list on its first trade
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class IpoWatch(Base):
    """A company name to watch for an IPO (OpenAI, SpaceX...): its SEC filings are searched daily, and any IPO calendar
    entry with this name alerts whatever its size."""
    __tablename__ = "ipo_watch"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PolicyEvent(Base):
    """A law, budget measure or regulation read from the headlines (policy.py), with the industries / companies it hits
    (`targets`: [{industry | symbol, dir up|down|unknown, why, by rules|llm|you, removed?}]). Shown on the charts of the
    stocks it names (event layer); never scored."""
    __tablename__ = "policy_events"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)          # pol:<md5 of the link>
    at: Mapped[datetime] = mapped_column(DateTime, index=True)               # published (Colombo, naive)
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(String(400), nullable=True)
    source: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kind: Mapped[str] = mapped_column(String(20))                            # budget | tax | trade | monetary | sector_reg
    stage: Mapped[str] = mapped_column(String(12))                           # proposed | announced | enacted
    importance: Mapped[int | None] = mapped_column(Integer, nullable=True)
    targets: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="auto")          # auto | confirmed | hidden | auto_hidden
    sources: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    llm: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    basket: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)  # {group: {label, x5, n}} after 5 sessions
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RateEvent(Base):
    """A Sri Lanka rate or macro release (lk_rates.py): a CBSL policy-rate decision, a CCPI / NCPI inflation figure, GDP.
    From TradingView's economic calendar (scheduled dates, consensus, actual) and the policy-rate history (decisions
    since 2003). `id` = kind:date. `actual` is empty until it is released."""
    __tablename__ = "rate_events"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(12), index=True)                 # decision | cpi | ncpi | gdp | crr
    date: Mapped[date] = mapped_column(Date, index=True)
    at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)      # UTC, as the calendar gives it
    title: Mapped[str] = mapped_column(String(120))
    actual: Mapped[float | None] = mapped_column(Float, nullable=True)
    previous: Mapped[float | None] = mapped_column(Float, nullable=True)
    forecast: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="calendar")       # calendar | history
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BondQuote(Base):
    """A Sri Lanka government bond's quoted yield, as reported by dealers (EconomyNext's market reports, twice a day)."""
    __tablename__ = "bond_quotes"
    __table_args__ = (UniqueConstraint("date", "session", "maturity"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    session: Mapped[str] = mapped_column(String(6))                           # open | close
    maturity: Mapped[date] = mapped_column(Date)
    years: Mapped[float] = mapped_column(Float)                               # years to maturity on `date`
    bid: Mapped[float] = mapped_column(Float)                                 # yield % (the higher, buyers' figure)
    ask: Mapped[float] = mapped_column(Float)
    mid: Mapped[float] = mapped_column(Float)
    prev_mid: Mapped[float | None] = mapped_column(Float, nullable=True)      # the previous quote the report compares with
    url: Mapped[str | None] = mapped_column(String(300), nullable=True)


class BillAuction(Base):
    """One weekly T-bill auction, per tenor (3, 6, 12 months; tenor 0 = the whole auction): the yield and how much was
    offered and sold, in LKR billion (EconomyNext's auction report). Sold ÷ offered is the demand shown on RATES."""
    __tablename__ = "bill_auctions"
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    tenor: Mapped[int] = mapped_column(Integer, primary_key=True)
    yield_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    change_bp: Mapped[float | None] = mapped_column(Float, nullable=True)
    offered_bn: Mapped[float | None] = mapped_column(Float, nullable=True)
    sold_bn: Mapped[float | None] = mapped_column(Float, nullable=True)
    url: Mapped[str | None] = mapped_column(String(300), nullable=True)


class LkBond(Base):
    """A Sri Lanka rupee treasury bond priced on TradingView (exchange OTCB, ICE evaluated prices), found by symbol
    search; coupon and maturity are read from its description ("Government of Sri Lanka 10.85% 15-AUG-2036")."""
    __tablename__ = "lk_bonds"
    isin: Mapped[str] = mapped_column(String(16), primary_key=True)
    coupon: Mapped[float] = mapped_column(Float)                              # % a year, paid twice a year
    maturity: Mapped[date] = mapped_column(Date, index=True)
    description: Mapped[str] = mapped_column(String(120))
    seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class LkBondPrice(Base):
    """One bond's daily clean price (ICE, via TradingView) and the yield to maturity worked out from it (lk_curve.ytm)."""
    __tablename__ = "lk_bond_prices"
    isin: Mapped[str] = mapped_column(String(16), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True, index=True)
    clean: Mapped[float] = mapped_column(Float)
    ytm: Mapped[float | None] = mapped_column(Float, nullable=True)           # % a year (semi-annual)
    stale: Mapped[bool] = mapped_column(Boolean, default=False)               # the price had not changed for 10+ sessions


class CreditRating(Base):
    """A rating action on Sri Lanka's sovereign rating (S&P, Moody's, Fitch), read from news headlines or entered by hand."""
    __tablename__ = "credit_ratings"
    __table_args__ = (UniqueConstraint("agency", "date", "scale"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agency: Mapped[str] = mapped_column(String(12))                           # S&P | Moody's | Fitch
    date: Mapped[date] = mapped_column(Date, index=True)
    rating: Mapped[str] = mapped_column(String(8))
    scale: Mapped[str] = mapped_column(String(6), default="fc")               # fc (foreign currency) | lc (local currency)
    outlook: Mapped[str | None] = mapped_column(String(20), nullable=True)
    action: Mapped[str | None] = mapped_column(String(12), nullable=True)     # upgrade | downgrade | affirm | new
    title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    source: Mapped[str] = mapped_column(String(10), default="headline")       # headline | manual
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)


class RateArticle(Base):
    """A market report read for rates (once each): what it gave, so a restart never reads or alerts twice."""
    __tablename__ = "rate_articles"
    url: Mapped[str] = mapped_column(String(300), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))                             # bonds | bills | other
    date: Mapped[date | None] = mapped_column(Date, nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class UserAlert(Base):
    """One account's own alert rule on a stock (price crosses a level, big day move, volume spike, a new pattern...).
    `params` depends on `kind` (alerts.KINDS). It fires at most once a day; `once` rules switch themselves off after firing."""
    __tablename__ = "user_alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True, default=LOCAL_UID)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    once: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_fired: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fired_count: Mapped[int] = mapped_column(Integer, default=0)


class AlertEvent(Base):
    """The inbox: everything that was announced to one account (its own alert rules, plus the engines' alerts for the
    Telegram owner). `key` makes an event happen once per day even across restarts (it replaces the old in-memory set)."""
    __tablename__ = "alert_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True, default=LOCAL_UID)
    alert_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    symbol: Mapped[str | None] = mapped_column(String(20), index=True, nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    kind: Mapped[str] = mapped_column(String(30))
    text: Mapped[str] = mapped_column(Text)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    key: Mapped[str | None] = mapped_column(String(120), index=True, nullable=True)
    # structured details for the inbox to sort, chip and fold without reading the text (results: grade, rank, needs_check...)
    data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class Note(Base):
    """A note on a stock, on a position, or free-standing; the trade journal is the notes tagged `review`/`trade`."""
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True, default=LOCAL_UID)
    symbol: Mapped[str | None] = mapped_column(String(20), index=True, nullable=True)
    position_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    body: Mapped[str] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PositionReview(Base):
    """The engines' review of one account's open position in a stock (HOLD / TRIM / SELL, suggested stop), made from the
    same evening's analysis. The shared Analysis row is position-free; this is the per-account layer on top of it."""
    __tablename__ = "position_reviews"
    __table_args__ = (UniqueConstraint("user_id", "symbol"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    position_id: Mapped[int] = mapped_column(Integer)
    date: Mapped[date] = mapped_column(Date)
    verdict: Mapped[str] = mapped_column(String(10))
    score: Mapped[float] = mapped_column(Float)
    verdict_analyst: Mapped[str | None] = mapped_column(String(10), nullable=True)
    score_analyst: Mapped[float | None] = mapped_column(Float, nullable=True)
    verdict_smc: Mapped[str | None] = mapped_column(String(10), nullable=True)
    score_smc: Mapped[float | None] = mapped_column(Float, nullable=True)
    recommendation: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class JobRun(Base):
    __tablename__ = "job_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job: Mapped[str] = mapped_column(String(40))
    run_date: Mapped[date] = mapped_column(Date)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    message: Mapped[str | None] = mapped_column(Text)


def _engine_args(url: str) -> dict[str, Any]:
    if not url.startswith("sqlite"):
        return {}
    args: dict[str, Any] = {"connect_args": {"timeout": 20}}                     # wait up to 20 s for a write lock
    if ":memory:" not in url and url.rstrip("/") != "sqlite:":
        # more connections than SQLAlchemy's default 5 + 10, and longer to get one: the watchers, the evening run and the
        # pages people have open all read at once (WAL lets them), and the Pi is slow; with 15 the pool ran dry for
        # 30 s during an evening run (4 Dec 2026). An SQLite connection costs a few MB at most.
        args.update(pool_size=10, max_overflow=30, pool_timeout=60)
    return args


engine = create_engine(database_url(), future=True, **_engine_args(database_url()))


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_conn, _):  # pragma: no cover - sqlite only
    if engine.dialect.name == "sqlite":
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)


def init_db() -> None:
    _watchlist_per_user()
    Base.metadata.create_all(engine)
    _add_missing_columns()
    _intraday_unique_with_source()
    _owner_for_old_rows()
    _lists_for_old_watchlists()
    _date_undated_headlines()


def _add_missing_columns() -> None:
    """Tiny migration step: add columns introduced after a table was first created (SQLite)."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in have:
                    conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN "{col.name}" {col.type.compile(engine.dialect)}'))


def _intraday_unique_with_source() -> None:
    """The 1m timeframe is held twice for the same minute (cse.lk trades and TradingView bars), so the intraday table's
    unique key must include the source. SQLite cannot alter a constraint: rebuild the table once, keeping every row."""
    from sqlalchemy import text
    with engine.begin() as conn:
        row = conn.execute(text("SELECT sql FROM sqlite_master WHERE type='table' AND name='prices_intraday'")).first()
        if not row or not row[0] or "UNIQUE (symbol, interval, ts, source)" in row[0] or engine.dialect.name != "sqlite":
            return
        conn.execute(text("ALTER TABLE prices_intraday RENAME TO prices_intraday_old"))
        for (name,) in conn.execute(text("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='prices_intraday_old' AND sql IS NOT NULL")).all():
            conn.execute(text(f'DROP INDEX "{name}"'))
        PriceIntraday.__table__.create(conn)
        cols = ", ".join(c.name for c in PriceIntraday.__table__.columns)
        conn.execute(text(f"INSERT INTO prices_intraday ({cols}) SELECT {cols} FROM prices_intraday_old"))
        conn.execute(text("DROP TABLE prices_intraday_old"))


def _watchlist_per_user() -> None:
    """Accounts (sign-in) made the watchlist per user: its key changed from the symbol to (user, symbol). SQLite cannot
    change a primary key, so the old table is rebuilt once; its rows become the local user's."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    if not insp.has_table("watchlist") or "user_id" in {c["name"] for c in insp.get_columns("watchlist")}:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE watchlist RENAME TO watchlist_old"))
        WatchlistItem.__table__.create(conn)
        conn.execute(text("INSERT INTO watchlist (user_id, symbol, added_at, notes) "
                          "SELECT :uid, symbol, added_at, notes FROM watchlist_old ORDER BY added_at"), {"uid": LOCAL_UID})
        conn.execute(text("DROP TABLE watchlist_old"))


# display preferences the web app stores (prefs.ts): before accounts they were global, now each account has its own
_USER_PREF_KEYS = ("catalog",)
_USER_PREF_PREFIXES = ("stock:",)


def _owner_for_old_rows() -> None:
    """Rows made before accounts existed belong to the local user: positions get user_id 'local', and the web app's
    display preferences are copied into the local user's preferences (once)."""
    from sqlalchemy import text
    with engine.begin() as conn:
        conn.execute(text("UPDATE positions SET user_id = :uid WHERE user_id IS NULL"), {"uid": LOCAL_UID})
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_positions_user_id ON positions (user_id)"))
        if engine.dialect.name != "sqlite" or conn.execute(text("SELECT 1 FROM preferences WHERE key = 'user_prefs_migrated'")).first():
            return
        for key, value in conn.execute(text("SELECT key, value FROM preferences")).all():
            if key in _USER_PREF_KEYS or key.startswith(_USER_PREF_PREFIXES):
                conn.execute(text("INSERT OR IGNORE INTO user_prefs (user_id, key, value) VALUES (:u, :k, :v)"),
                             {"u": LOCAL_UID, "k": key, "v": value})
        conn.execute(text("INSERT INTO preferences (key, value) VALUES ('user_prefs_migrated', 'true')"))


def _lists_for_old_watchlists() -> None:
    """Named lists were added after the watchlist: every account that tracks stocks but has no list yet gets
    "Watchlist 1" holding those stocks (once; later accounts get theirs when they first open the home page)."""
    from sqlalchemy import text
    with engine.begin() as conn:
        users = [r[0] for r in conn.execute(text(
            "SELECT DISTINCT user_id FROM watchlist WHERE user_id NOT IN (SELECT user_id FROM watchlist_groups)")).all()]
        for uid in users:
            gid = conn.execute(text("INSERT INTO watchlist_groups (user_id, name, sort_order, created_at) "
                                    "VALUES (:u, 'Watchlist 1', 0, CURRENT_TIMESTAMP)"), {"u": uid}).lastrowid
            conn.execute(text("INSERT INTO watchlist_group_items (group_id, symbol, added_at) "
                              "SELECT :g, symbol, added_at FROM watchlist WHERE user_id = :u"), {"g": gid, "u": uid})


def _date_undated_headlines() -> None:
    """Daily Mirror's feed dates items as '2026-11-05 12:00:00', which the first feed reader could not parse, so those
    headlines were stored undated and never counted. Give them the time they were fetched (the feed shows only recent items)."""
    from sqlalchemy import text
    with engine.begin() as conn:
        conn.execute(text("UPDATE headlines SET published = fetched_at WHERE published IS NULL"))
