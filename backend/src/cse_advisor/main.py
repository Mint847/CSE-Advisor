"""FastAPI app: JSON API + SSE live quotes + scheduler + serves the built React frontend.

Run:  python -m cse_advisor.main     (or: uvicorn cse_advisor.main:app)
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from contextlib import asynccontextmanager
from datetime import date
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import Integer, func, select

from .strategy.recommend import plan_summary, split_engines
from . import engine as eng
from . import accounts, admin_prices, alerts_api, assist_api, auth, review_queue, discovery_api, drivers_api, dividends_api, earnings_api, econ_api, eqs, globalstocks_api, instruments, instruments_api, lk_econ, lk_imf, lk_isb, market_api, position_ops, quant_api, ingest, jobs, journal, portfolio, rates_api, screener, telegram_bot, world_api
from .auth import User, current_user, require_admin
from .config import FRONTEND_DIST, env, pattern_catalog, settings
from .cse_client import CDN
from .db import (
    Analysis, Announcement, CorporateAction, FinancialReport, Fundamental, JobRun, MarketDaily, Note, Position, PositionReview, Preference, PriceDaily,
    SessionLocal, Security, WatchlistItem, init_db,
)
from .db import LOCAL_UID
from .live import live, market_open

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("cse_advisor")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    tz = settings()["market"]["timezone"]
    hh, mm = map(int, settings()["market"]["eod_job_time"].split(":"))
    sched = BackgroundScheduler(timezone=tz)
    sched.add_job(jobs.run_eod, CronTrigger(day_of_week="mon-fri", hour=hh, minute=mm, timezone=tz), id="eod",
                  misfire_grace_time=24 * 3600, coalesce=True)
    # the watchdog: a PC that slept through the run (or an app that was off) catches up as soon as it is awake. No misfire
    # limit, so after a sleep it fires at once instead of being dropped as late.
    sched.add_job(jobs.ensure_fresh, IntervalTrigger(minutes=jobs.CHECK_MINUTES, timezone=tz), id="eod_watchdog", coalesce=True,
                  max_instances=1, misfire_grace_time=None)
    # world stocks (GLB): after the US close (about 02:30 Colombo), and caught up hourly if the PC slept through it
    from . import globalstocks
    gh, gm = map(int, str(globalstocks.cfg().get("job_time", "07:00")).split(":"))
    sched.add_job(globalstocks.run_all, CronTrigger(hour=gh, minute=gm, timezone=tz), id="world", misfire_grace_time=6 * 3600, coalesce=True)
    sched.add_job(globalstocks.catch_up, IntervalTrigger(minutes=60, timezone=tz), id="world_watchdog", coalesce=True, max_instances=1,
                  misfire_grace_time=None)
    # the results watcher: cse.lk's new financial statements, every few minutes, alerting as soon as one is read
    from . import results_watch
    ew = settings().get("earnings") or {}
    sched.add_job(results_watch.poll, IntervalTrigger(minutes=int((ew.get("watch") or {}).get("every_minutes", 5)), timezone=tz), id="results_watch",
                  coalesce=True, max_instances=1, misfire_grace_time=None)
    sched.add_job(results_watch.due_heads_up, CronTrigger(hour=int(ew.get("due_heads_up_hour", 8)), minute=5, timezone=tz), id="results_due",
                  misfire_grace_time=4 * 3600, coalesce=True)
    # world stocks' results (around each due report, and the whole list every few hours) and IPO pre-alerts
    from . import ipo_watch, world_earnings
    we = world_earnings.cfg()
    sched.add_job(world_earnings.poll, IntervalTrigger(minutes=int(we["watch_every_minutes"]), timezone=tz), id="world_results",
                  coalesce=True, max_instances=1, misfire_grace_time=None)
    sched.add_job(world_earnings.heads_up, CronTrigger(hour=int(we["heads_up_hour"]), minute=5, timezone=tz), id="world_due",
                  misfire_grace_time=4 * 3600, coalesce=True)
    sched.add_job(ipo_watch.poll, IntervalTrigger(minutes=15, timezone=tz), id="ipo_watch", coalesce=True, max_instances=1, misfire_grace_time=None)
    # world stocks live: intraday moves, today's candle and breaking news while each market is active
    from . import world_live
    sched.add_job(world_live.poll, IntervalTrigger(minutes=int(world_live.cfg()["every_minutes"]), timezone=tz), id="world_live",
                  coalesce=True, max_instances=1, misfire_grace_time=None)
    try:                                        # the owner's world / IPO alert rules, so the ALERTS page shows them from the start
        from . import rates_alerts, world_alerts
        world_alerts.ensure_default_rules()
        rates_alerts.ensure_default_rule()
        from . import impact_alerts
        impact_alerts.ensure_default_rule()
    except Exception as exc:  # noqa: BLE001
        log.warning("world alert rules: %s", exc)
    # Sri Lanka rates: the news feed every 5 min (06:00-22:00), the calendar every 6 h, and on a decision / inflation day
    # both every 2 min until the figure is in; heads-ups the evening before and early on the day
    from . import lk_rates, rates_study
    rc = lk_rates.cfg()
    sched.add_job(lk_rates.poll_feed, IntervalTrigger(minutes=int(rc["feed_every_minutes"]), timezone=tz), id="rates_feed", coalesce=True,
                  max_instances=1, misfire_grace_time=None)
    sched.add_job(lk_rates.poll_policy, IntervalTrigger(hours=6, timezone=tz), id="rates_calendar", coalesce=True, max_instances=1,
                  misfire_grace_time=None)
    sched.add_job(lk_rates.release_watch, IntervalTrigger(minutes=int(rc["release_every_minutes"]), timezone=tz), id="rates_decision",
                  coalesce=True, max_instances=1, misfire_grace_time=None)
    sched.add_job(lk_rates.heads_up, CronTrigger(hour=18, minute=0, timezone=tz), id="rates_due_eve", misfire_grace_time=2 * 3600, coalesce=True)
    sched.add_job(lk_rates.heads_up, CronTrigger(hour=6, minute=15, timezone=tz), id="rates_due", misfire_grace_time=3600, coalesce=True)
    # the event layer: laws / budget / regulation from the stored headlines (EconomyNext's come with the rates feed)
    from . import policy
    sched.add_job(policy.scan_headlines, IntervalTrigger(minutes=15, timezone=tz), id="policy_scan", coalesce=True, max_instances=1,
                  misfire_grace_time=None)
    # Sri Lanka economic figures (GDP sectors, production, confidence, core / food inflation, trade, debt, taxes) every 12 h
    # (about 2.5 min of TradingView requests); fuel prices and electricity tariffs from the stored headlines
    sched.add_job(lk_econ.update, IntervalTrigger(hours=12, timezone=tz), id="econ_series",
                  coalesce=True, max_instances=1, misfire_grace_time=None)
    sched.add_job(admin_prices.scan_headlines, IntervalTrigger(minutes=15, timezone=tz), id="admin_prices", coalesce=True, max_instances=1,
                  misfire_grace_time=None)
    from . import impact_alerts
    sched.add_job(impact_alerts.shocks, CronTrigger(day_of_week="mon-fri", hour=8, minute=20, timezone=tz), id="impact_shocks",
                  misfire_grace_time=3600, coalesce=True)
    sched.add_job(rates_study.run, CronTrigger(day=1, hour=3, minute=30, timezone=tz), id="rates_study", misfire_grace_time=24 * 3600, coalesce=True)
    # the government bond curve (every listed bond's ICE price on TradingView): mid-morning and mid-afternoon on weekdays
    from . import lk_curve
    for hh, mm in ((10, 30), (15, 30)):
        sched.add_job(lk_curve.update, CronTrigger(day_of_week="mon-fri", hour=hh, minute=mm, timezone=tz), id=f"yield_curve_{hh}",
                      misfire_grace_time=3600, coalesce=True, max_instances=1)
    # breakouts: the close's verdict right after the CSE close (the live watcher runs inside live.py), GLB each morning
    from .breakouts import eod as brk_eod
    sched.add_job(lambda: brk_eod.close_check(closes=_closing_quotes()), CronTrigger(day_of_week="mon-fri", hour=14, minute=42, timezone=tz),
                  id="breakout_close", misfire_grace_time=3600, coalesce=True)
    sched.add_job(brk_eod.glb_morning, CronTrigger(day_of_week="tue-sat", hour=6, minute=40, timezone=tz), id="breakout_glb",
                  misfire_grace_time=4 * 3600, coalesce=True)

    sched.add_job(lk_curve.resume, IntervalTrigger(minutes=20, timezone=tz), id="yield_curve_resume", coalesce=True, max_instances=1,
                  misfire_grace_time=None)           # finishes the first-time load if it stopped (a busy database)

    def _curve_start() -> None:                              # on its own, not behind the rates backfill (that can take 20 minutes)
        log.info("yield curve catch-up: %s", lk_curve.catch_up())

    def _rates_start() -> None:
        lk_rates.catch_up()
        if rates_study.saved() is None or 60 not in (rates_study.saved() or {}).get("horizons", []):
            rates_study.run()                                    # (again once, for the 60-session horizon)
        from . import rates_sensitivity
        if rates_sensitivity.saved() is None:
            rates_sensitivity.run()
        from . import factor_links
        if factor_links.saved() is None:
            factor_links.run()                                   # the event layer's measured links (then nightly in jobs.py)
        from . import routed_study
        if routed_study.saved() is None:
            routed_study.run()                                   # the held-out test of the routing (then weekly)
    # corporate actions (dividends, director dealings) for every listed company: the last week each evening, a one-time
    # backfill at start-up, and dividend alerts each morning
    from . import dividends
    sched.add_job(dividends.alert_due, CronTrigger(day_of_week="mon-fri", hour=8, minute=10, timezone=tz), id="dividend_due",
                  misfire_grace_time=4 * 3600, coalesce=True)
    from . import brief                                         # the morning brief, 08:30 Colombo on weekdays
    sched.add_job(brief.run, CronTrigger(day_of_week="mon-fri", hour=8, minute=30, timezone=tz), id="brief",
                  misfire_grace_time=2 * 3600, coalesce=True)
    def _drivers_start() -> None:                            # the first time: 5 years of FX / commodities, the drivers' history
        from . import drivers, fxcom
        try:
            fxcom.top_up()
            drivers.poll()
        except Exception as exc:  # noqa: BLE001
            log.warning("drivers start: %s", exc)
    def _breakouts_start() -> None:                          # the first time: the level book for every watched stock (then each evening)
        from .db import LevelBook
        try:
            with SessionLocal() as s:
                empty = s.scalar(select(func.count()).select_from(LevelBook)) == 0
            if empty:
                from .breakouts import levels as brk_levels
                log.info("breakout level book: %s", brk_levels.build())
        except Exception as exc:  # noqa: BLE001
            log.warning("breakout book start: %s", exc)
    for delay, fn in ((60, _curve_start), (120, world_earnings.poll), (150, ipo_watch.poll), (180, _rates_start), (240, dividends.catch_up), (300, _drivers_start),
                      (360, _breakouts_start), (420, instruments.catch_up), (540, lk_econ.catch_up),
                      (600, lk_imf.catch_up), (660, lk_isb.catch_up)):     # at start-up too (catches up when the figures are old)
        t = threading.Timer(delay, fn)
        t.daemon = True
        t.start()
    sched.start()
    threading.Thread(target=jobs.startup_catch_up, daemon=True, name="catch-up").start()
    globalstocks.catch_up_later()
    tg_stop = telegram_bot.start_polling()
    task = asyncio.create_task(live.run())
    log.info("CSE Advisor ready; EOD job daily at %s %s", settings()["market"]["eod_job_time"], tz)
    yield
    task.cancel()
    tg_stop.set()
    sched.shutdown(wait=False)


app = FastAPI(title="CSE Advisor", lifespan=lifespan)
app.include_router(alerts_api.router)         # alerts, inbox, notes
app.include_router(market_api.router)         # heatmap, news feed, calendar, key stats, quote card
app.include_router(rates_api.router)
app.include_router(dividends_api.router)
app.include_router(discovery_api.router)      # INSD, FLOW, RV
app.include_router(drivers_api.router)        # DRV, FX, PARK
app.include_router(instruments_api.router)    # indices, currencies, commodities as securities (/sec/ASPI, USDLKR GP)
app.include_router(econ_api.router)            # Sri Lanka releases, surprises, liquidity, fuel / power / tax (Phase C)
app.include_router(assist_api.router)         # phone notifications, BRIEF, ASK, AI spending       # DVD, a stock's dividends, PORT income and cash          # Sri Lanka rates (RATES page, MKT card)
app.include_router(world_api.router)          # GLB extras: world earnings, filings, report calendar, IPOs (before the /{symbol} routes)
app.include_router(globalstocks_api.router)   # world stocks (GLB)
app.include_router(quant_api.router)          # quant figures (QNT, gs-quant maths)
app.include_router(earnings_api.router)       # earnings card, typed-in EPS, Results page (RES)

PUBLIC_API = {"/api/auth/config"}


@app.middleware("http")
async def auth_gate(request: Request, call_next):
    """Every /api call needs a valid Firebase ID token when sign-in is on (except the public sign-in config). Checked
    here once for all routes, so no route can forget it; the routes read the caller from Depends(current_user)."""
    path = request.url.path
    if path.startswith("/api/") and path not in PUBLIC_API:
        try:
            request.state.user = await asyncio.to_thread(current_user, request)
        except HTTPException as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code,
                                headers={"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None)
    response = await call_next(request)
    if not path.startswith("/__/"):          # Firebase's own sign-in helper pages keep Firebase's headers
        for k, v in security_headers().items():
            response.headers.setdefault(k, v)
    return response


def security_headers() -> dict[str, str]:
    """Headers that don't break sign-in: framing only by our own pages (the auth iframe), no COOP (it breaks the
    Google pop-up), and a CSP listing exactly what Firebase sign-in loads."""
    pid = auth.project_id()
    fb = f" https://{pid}.firebaseapp.com" if pid else ""
    emu = f" http://{auth.emulator_host()}" if auth.emulator_host() else ""     # local testing only (demo-* projects)
    csp = ("default-src 'self'; script-src 'self' https://apis.google.com; style-src 'self' 'unsafe-inline'; "
           "img-src 'self' data: blob: https:; font-src 'self' data:; "
           f"connect-src 'self' https://*.googleapis.com https://apis.google.com{emu}; "
           f"frame-src 'self'{fb} https://apis.google.com https://accounts.google.com{emu}; "
           "frame-ancestors 'self'; object-src 'none'; base-uri 'self'; form-action 'self'")
    return {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "SAMEORIGIN", "Content-Security-Policy": csp,
            "Referrer-Policy": "strict-origin-when-cross-origin",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()"}


def _latest(s, symbol: str) -> Analysis | None:
    return s.scalar(select(Analysis).where(Analysis.symbol == symbol).order_by(Analysis.date.desc()))


def _require_tracked(s, u: User, symbol: str) -> None:
    """Refreshing a stock's data is for stocks you watch or hold (or the admin): it costs requests to cse.lk / TradingView."""
    if not u.admin and symbol not in accounts.user_symbols(s, u.uid):
        raise HTTPException(403, "Add the stock to your watchlist first.")


def _cap(name: str, default: int) -> int:
    return int((settings().get("accounts") or {}).get(name, default))


# ============================================================================ account
class ProfileIn(BaseModel):
    first_name: str = ""
    last_name: str = ""


@app.get("/api/auth/config")
def auth_config() -> dict[str, Any]:
    """Public: whether sign-in is on, and the Firebase web config (public values that identify the project)."""
    return auth.public_config()


def _me(s, u: User, row) -> dict[str, Any]:
    out = accounts.profile_dict(row, u) | {"auth": auth.enabled()}
    if u.admin:
        out["local_data"] = accounts.local_data_counts(s) if u.uid != LOCAL_UID else {}
        out["telegram_owner"] = accounts.telegram_owner(s) == u.uid
    return out


@app.get("/api/me")
def me(u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        return _me(s, u, accounts.ensure_profile(s, u))


@app.post("/api/me")
def me_signed_in(body: ProfileIn, u: User = Depends(current_user)) -> dict[str, Any]:
    """Called once after each sign-in with the name typed at sign-up (if any): creates the profile on the first sign-in
    and only ever fills empty fields."""
    with SessionLocal.begin() as s:
        return _me(s, u, accounts.ensure_profile(s, u, body.first_name, body.last_name))


@app.put("/api/me")
def me_rename(body: ProfileIn, u: User = Depends(current_user)) -> dict[str, Any]:
    if not body.first_name.strip():
        raise HTTPException(400, "Enter your first name.")
    with SessionLocal.begin() as s:
        return _me(s, u, accounts.set_name(s, u, body.first_name, body.last_name))


@app.delete("/api/me")
def me_delete(u: User = Depends(current_user)) -> dict[str, Any]:
    """Delete this account's data (watchlist, positions, preferences, profile). The browser then deletes the Firebase
    account itself, after re-authenticating."""
    if u.uid == LOCAL_UID:
        raise HTTPException(400, "Sign-in is off: there is no account to delete.")
    with SessionLocal.begin() as s:
        return {"ok": True, "deleted": accounts.delete_account_data(s, u.uid)}


@app.post("/api/me/claim-local")
def me_claim_local(u: User = Depends(require_admin)) -> dict[str, Any]:
    """Move the data made before sign-in was switched on (watchlist, positions, preferences) into this account."""
    with SessionLocal.begin() as s:
        return {"ok": True, "moved": accounts.claim_local(s, u.uid)}


@app.post("/api/me/telegram-owner")
def me_telegram_owner(u: User = Depends(require_admin)) -> dict[str, Any]:
    """Make the Telegram digest and alerts report on this account's watchlist and positions."""
    with SessionLocal.begin() as s:
        accounts.set_telegram_owner(s, u.uid)
    return {"ok": True}


# ============================================================================ watchlist
class AddReq(BaseModel):
    query: str
    list_id: int | None = None          # the list to put it on (the first list when omitted)


class ListIn(BaseModel):
    name: str


def _watch_row(s, uid: str, symbol: str) -> dict[str, Any]:
    sec = s.get(Security, symbol)
    a = accounts.view(s, uid, _latest(s, symbol))
    closes = s.scalars(select(PriceDaily.close).where(PriceDaily.symbol == symbol).order_by(PriceDaily.date.desc()).limit(60)).all()[::-1]
    q = live.quotes.get(symbol)
    ro, ra = split_engines(a.recommendation if a else None)
    rs = (a.recommendation or {}).get("smc") if a else None
    agree = (a.recommendation or {}).get("agreement") if a else None
    last = q["close"] if q else (closes[-1] if closes else None)
    top = next((p for p in (a.patterns if a else []) if p["status"] in ("confirmed", "forming") and p.get("category") != "level"), None)
    return {
        "symbol": symbol, "name": sec.name if sec else symbol, "sector": sec.sector if sec else None,
        "logo": f"{CDN}cmt/{sec.logo_path}" if sec and sec.logo_path else None,
        "price": last, "change_pct": q["change_pct"] if q else (((closes[-1] / closes[-2]) - 1) * 100 if len(closes) > 1 else None),
        "sparkline": closes, "verdict": a.verdict if a else None, "score": a.score if a else None,
        "analysis_date": a.date.isoformat() if a else None,
        "trend": a.trend["state"] if a else None,
        "liquidity_grade": a.liquidity["grade"] if a else None, "liquidity_regime": a.liquidity["regime"] if a else None,
        "top_pattern": {"name": top["name"], "direction": top["direction"], "status": top["status"], "priority": top["priority"]} if top else None,
        "plan": plan_summary(ro.get("plan")),
        "summary": ro.get("explanation", {}).get("summary") if ro else None,
        "verdict_analyst": a.verdict_analyst if a else None, "score_analyst": a.score_analyst if a else None,
        "plan_analyst": plan_summary((ra or {}).get("plan")),
        "zone1": ((a.levels or {}).get("confluence") or {}).get("zone1") if a else None,
        "summary_analyst": (ra or {}).get("explanation", {}).get("summary") if ra else None,
        "verdict_smc": a.verdict_smc if a else None, "score_smc": a.score_smc if a else None,
        "plan_smc": plan_summary((rs or {}).get("plan")),
        "summary_smc": (rs or {}).get("explanation", {}).get("summary") if rs else None,
        "agreement": agree,
    }


@app.get("/api/watchlist")
def get_watchlist(list_: str | None = Query(None, alias="list"), u: User = Depends(current_user)) -> list[dict[str, Any]]:
    """The caller's stocks with the engines' verdicts. `list` = a list id, or "portfolio" (stocks with an open position);
    without it, every stock the account tracks."""
    with SessionLocal.begin() as s:                 # begin(): the first call makes "Watchlist 1" for a new account
        try:
            if list_ is None:
                syms = accounts.watchlist_symbols(s, u.uid)
            elif list_ == "portfolio":
                syms = accounts.held_symbols(s, u.uid)
            else:
                syms = accounts.group_symbols(s, u.uid, int(list_))
        except accounts.ListError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, "list must be a list id or 'portfolio'") from exc
        return [_watch_row(s, u.uid, sym) for sym in syms]


@app.get("/api/watchlist/names")
def watchlist_names(u: User = Depends(current_user)) -> list[dict[str, Any]]:
    """Every stock the account tracks, symbol and name only: for pickers and the command line. The full /api/watchlist
    builds every engine column for every stock (seconds on the Pi), which a drop-down doesn't need."""
    with SessionLocal.begin() as s:
        syms = accounts.watchlist_symbols(s, u.uid)
        names = {x.symbol: x.name for x in s.scalars(select(Security).where(Security.symbol.in_(syms)))} if syms else {}
    return [{"symbol": x, "name": names.get(x) or x} for x in syms]


@app.post("/api/watchlist")
def add_watchlist(req: AddReq, u: User = Depends(current_user)) -> dict[str, Any]:
    try:
        sym = ingest.add_to_watchlist(req.query, u.uid, None if u.admin else _cap("max_watchlist", 30), req.list_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    try:
        with SessionLocal.begin() as s:
            r = eng.analyze_symbol(s, sym)
    except Exception as exc:                  # the stock is already added: the setup queue tries again in a minute
        log.warning("first analysis failed for %s: %s", sym, exc)
        r = None
    from . import setup_queue, value_store
    if r is None:
        setup_queue.add("analyse", sym, delay=-1)   # ahead of the slower steps already waiting
    value_store.on_add(sym)                   # its statements' cash flow pages and its intrinsic value, on the setup queue
    _ROWS_MEMO.pop(u.uid, None)               # the Sectors tab shows the new list chip at once
    return {"symbol": sym, "analysed": r is not None,
            "note": None if r is not None else "Added. Its price history is still loading: the analysis appears within a few minutes."}


@app.delete("/api/watchlist/{symbol}")
def del_watchlist(symbol: str, list_: int | None = Query(None, alias="list"), u: User = Depends(current_user)) -> dict[str, Any]:
    """Take a stock off one list (`list`), or off every list. Off its last list it stops being tracked."""
    try:
        untracked = ingest.remove_from_watchlist(symbol, u.uid, list_)
    except accounts.ListError as exc:
        raise HTTPException(404, str(exc)) from exc
    _ROWS_MEMO.pop(u.uid, None)
    return {"removed": symbol, "untracked": untracked}


# ---------------------------------------------------------------- named lists (home page tabs)
@app.get("/api/lists")
def get_lists(u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        return {"lists": accounts.lists_overview(s, u.uid), "portfolio": len(accounts.held_symbols(s, u.uid)),
                "max_lists": 50 if u.admin else _cap("max_lists", 10)}


@app.post("/api/lists")
def create_list(body: ListIn, u: User = Depends(current_user)) -> dict[str, Any]:
    try:
        with SessionLocal.begin() as s:
            g = accounts.create_group(s, u.uid, body.name, 50 if u.admin else _cap("max_lists", 10))
            return {"id": g.id, "name": g.name}
    except accounts.ListError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.put("/api/lists/{gid}")
def rename_list(gid: int, body: ListIn, u: User = Depends(current_user)) -> dict[str, Any]:
    try:
        with SessionLocal.begin() as s:
            g = accounts.rename_group(s, u.uid, gid, body.name)
            return {"id": g.id, "name": g.name}
    except accounts.ListError as exc:
        raise HTTPException(404 if "not found" in str(exc) else 400, str(exc)) from exc


@app.delete("/api/lists/{gid}")
def delete_list(gid: int, u: User = Depends(current_user)) -> dict[str, Any]:
    """Delete a list. Stocks that were only on it stop being tracked."""
    try:
        with SessionLocal.begin() as s:
            return {"ok": True, "untracked": accounts.delete_group(s, u.uid, gid)}
    except accounts.ListError as exc:
        raise HTTPException(404 if "not found" in str(exc) else 400, str(exc)) from exc


# ---------------------------------------------------------------- every listed stock (the "All stocks" tab)
_ALL: dict[str, Any] = {"at": 0.0, "rows": []}


def _all_listed() -> list[dict[str, Any]]:
    """Every security in CSE's latest trade summary (one request, cached for a minute)."""
    import time as _t
    from .cse_client import client, ms_to_date
    if _ALL["rows"] and _t.monotonic() - _ALL["at"] < 60:
        return _ALL["rows"]
    rows = []
    for r in client().trade_summary():
        sym = r.get("symbol")
        if not sym:
            continue
        price = r.get("price") or r.get("closingPrice") or None
        rows.append({"symbol": sym, "name": r.get("name") or sym, "price": price, "change_pct": r.get("percentageChange") if price else None,
                     "volume": r.get("sharevolume"), "turnover": r.get("turnover"), "trades": r.get("tradevolume"),
                     "market_cap": r.get("marketCap"),
                     "traded": str(ms_to_date(r["lastTradedTime"])) if r.get("lastTradedTime") else None})
    _ALL["rows"], _ALL["at"] = rows, _t.monotonic()
    return rows


def _earnings_bulk() -> dict[str, dict[str, Any]]:
    """Every company's latest earnings figures and grade (the EPS card's, in one pass); empty if anything goes wrong."""
    try:
        from .analysis import earnings
        with SessionLocal() as s:
            return earnings.bulk(s)
    except Exception as exc:  # noqa: BLE001 - tables load without it
        log.warning("earnings columns: %s", exc)
        return {}


def _fiscal_bulk() -> dict[str, dict[str, Any]]:
    """Every company's net profit for the fiscal year so far against last year (screener fields); empty if anything goes wrong."""
    try:
        from .analysis import fiscal
        with SessionLocal() as s:
            return fiscal.bulk(s)
    except Exception as exc:  # noqa: BLE001 - tables load without it
        log.warning("fiscal columns: %s", exc)
        return {}


def _stock_rows(u: User) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every listed security with its latest price and where it sits for this account; each row also carries `scr` (its row in the
    latest candidate ranking, if it is liquid enough to be in it) and `quant` (its one-year risk figures, when known)."""
    try:
        listed = _all_listed()
    except Exception as exc:  # noqa: BLE001 - the CSE endpoints are unofficial
        log.warning("all stocks: %s", exc)
        raise HTTPException(502, "Couldn't reach the CSE for the list of stocks. Try again in a minute.") from exc
    run = screener.latest(u.uid)
    cand = {r["symbol"]: r for r in (run or {}).get("rows", [])}
    with SessionLocal.begin() as s:
        lists = accounts.symbol_lists(s, u.uid)
        held = set(accounts.held_symbols(s, u.uid))
        overview = accounts.lists_overview(s, u.uid)
    with SessionLocal() as s:
        from . import listed_meta, sectors
        kinds = listed_meta.lookup(s)
        cse_sec = sectors.lookup(s)                                           # the S&P/CSE-style group (display only)
    from .quant import columns as qcols
    with SessionLocal() as s:
        stored = qcols.for_symbols(s, list(ingest.watchlist_symbols(s)))      # the tracked stocks, from stored prices (exactly the QNT figures)
    quant = {k: r["quant"] for k, r in cand.items() if r.get("quant")}        # the liquid ones, from the last candidate run
    quant.update(stored)
    earn = _earnings_bulk()
    fy = _fiscal_bulk()
    from . import value_store
    with SessionLocal() as s:                                                 # last night's intrinsic values and cash flow readings
        ivs = {k: {"base": v.base, "grade": v.grade, "stage": v.stage, "fcf_yield": v.fcf_yield, "model": v.model, "price": v.price}
               for k, v in value_store.latest_map(s).items()}
    rows = [{**r, "quant": quant.get(r["symbol"]), "earn": earn.get(r["symbol"]), "fy": fy.get(r["symbol"]), "iv": ivs.get(r["symbol"]), "sector": kinds.get(r["symbol"], {}).get("sector"), "industry": kinds.get(r["symbol"], {}).get("industry"),
             "cse_sector": cse_sec.get(r["symbol"], sectors.OTHER),
             "lists": lists.get(r["symbol"], []), "held": r["symbol"] in held, "mine": bool(lists.get(r["symbol"])) or r["symbol"] in held, "scr": cand.get(r["symbol"]),
             "candidate": ({"qualifies": cand[r["symbol"]]["qualifies"], "hits": cand[r["symbol"]]["hits"], "rs_rank": cand[r["symbol"]]["rs_rank"]}
                           if r["symbol"] in cand else None)} for r in listed]
    return rows, overview


@app.get("/api/stocks/all")
def all_stocks(u: User = Depends(current_user)) -> dict[str, Any]:
    """Every listed security with its latest price, and where it sits for this account: on which lists, held, and whether it
    meets the candidate rule (SCR)."""
    rows, overview = _stock_rows(u)
    return {"lists": overview, "count": len(rows), "rows": [{k: v for k, v in r.items() if k not in ("scr", "mine")} for r in rows]}


_ROWS_MEMO: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def _stock_rows_cached(u: User, ttl: float = 20.0) -> list[dict[str, Any]]:
    """_stock_rows for the Sectors tab, kept 20 s per account (its chips and its list are two calls over the same rows; the
    CSE summary itself is cached 60 s). Adding or removing a stock clears it."""
    import time
    hit = _ROWS_MEMO.get(u.uid)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    rows, _ = _stock_rows(u)
    _ROWS_MEMO[u.uid] = (time.time(), rows)
    return rows


def _median(xs: list[float]) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


def _iv_mos(r: dict[str, Any]) -> float | None:
    iv = r.get("iv") or {}
    px = r.get("price") or iv.get("price")
    return (iv["base"] / px - 1) * 100 if iv.get("base") and px else None


def _sector_summary(code: str, rows: list[dict[str, Any]], idx: dict[str, Any] | None, tracked: set[str]) -> dict[str, Any]:
    from . import sectors
    traded = [r for r in rows if r.get("change_pct") is not None and r.get("traded", True)]
    ch = [r["change_pct"] for r in traded]
    pes = [(r.get("earn") or {}).get("pe") for r in rows]
    best = max(traded, key=lambda r: r["change_pct"], default=None)
    worst = min(traded, key=lambda r: r["change_pct"], default=None)
    return {"code": code, "name": sectors.name_of(code), "count": len(rows), "index": idx,
            "up": sum(1 for x in ch if x > 0), "down": sum(1 for x in ch if x < 0), "flat": sum(1 for x in ch if x == 0),
            "median_change": _median(ch), "turnover": sum((r.get("turnover") or 0) for r in rows),
            "market_cap": sum((r.get("market_cap") or 0) for r in rows) or None,
            "median_pe": _median([p for p in pes if p is not None and p > 0]), "median_iv_mos": _median([_iv_mos(r) for r in rows]),
            "best": {"symbol": best["symbol"], "change_pct": best["change_pct"]} if best else None,
            "worst": {"symbol": worst["symbol"], "change_pct": worst["change_pct"]} if worst else None,
            "tracked": sum(1 for r in rows if r["symbol"] in tracked)}


@app.get("/api/sectors")
def sectors_overview(u: User = Depends(current_user)) -> dict[str, Any]:
    """Every S&P/CSE-style sector: its stocks' count and breadth today and its index's move (the Sectors tab's chips)."""
    from . import sectors
    rows = _stock_rows_cached(u)
    with SessionLocal() as s:
        idx = sectors.indices(s)
        tracked = set(accounts.watchlist_symbols(s, u.uid))
    by: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by.setdefault(r["cse_sector"], []).append(r)
    order = list(sectors.CSE_SECTORS) + [sectors.OTHER]
    out = [_sector_summary(c, by[c], idx.get(c), tracked) for c in order if by.get(c)]
    return eng._jsonable({"sectors": out, "count": len(rows)})


@app.get("/api/sectors/{code}")
def sector_view(code: str, u: User = Depends(current_user)) -> dict[str, Any]:
    """One sector: every listed stock in it (the All stocks row), with the engines' verdicts for the ones this account
    tracks, and the sector's summary. Display only."""
    from . import sectors
    code = code.upper()
    if code not in sectors.CSE_SECTORS and code != sectors.OTHER:
        raise HTTPException(404, "unknown sector")
    rows = _stock_rows_cached(u)
    mine = [r for r in rows if r["cse_sector"] == code]
    with SessionLocal.begin() as s:
        idx = sectors.indices(s).get(code)
        tracked = set(accounts.watchlist_symbols(s, u.uid))
        out_rows = []
        for r in mine:
            row = {k: v for k, v in r.items() if k not in ("scr", "mine")}
            row["iv_mos"] = _iv_mos(r)
            row["tracked"] = r["symbol"] in tracked
            if row["tracked"]:
                w = _watch_row(s, u.uid, r["symbol"])
                row["watch"] = {k: w.get(k) for k in ("verdict", "score", "verdict_analyst", "score_analyst", "verdict_smc", "score_smc",
                                                      "agreement", "trend", "liquidity_grade", "top_pattern", "plan", "analysis_date")}
            out_rows.append(row)
    return eng._jsonable({"sector": _sector_summary(code, mine, idx, tracked), "rows": out_rows,
                          "sectors": [{"code": c, "name": n} for c, n in sectors.CSE_SECTORS.items()]})


class SectorMoveIn(BaseModel):
    symbol: str
    code: str | None = None


@app.put("/api/sectors/assign")
def sector_assign(body: SectorMoveIn, _: User = Depends(require_admin)) -> dict[str, Any]:
    """Put a stock in another sector (or undo with code = null): for the occasional company TradingView files oddly."""
    from . import sectors
    try:
        with SessionLocal.begin() as s:
            sectors.move(s, body.symbol.upper(), (body.code or "").upper() or None)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return {"ok": True, "symbol": body.symbol.upper(), "code": (body.code or "").upper() or None}


@app.get("/api/eqs/catalog")
def eqs_catalog(_: User = Depends(current_user)) -> dict[str, Any]:
    return eqs.catalog()


@app.post("/api/eqs/run")
def eqs_run(body: dict[str, Any], u: User = Depends(current_user)) -> dict[str, Any]:
    """Your own screen over every listed stock (see eqs.py)."""
    rows, _ = _stock_rows(u)
    try:
        return eng._jsonable(eqs.run(rows, body))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


# ============================================================================ stock data
class CorporateActionIn(BaseModel):
    kind: str = "rights"
    ex_date: date | None = None
    ratio_new: float | None = None
    ratio_old: float | None = None
    price: float | None = None
    listing_date: date | None = None
    ignore: bool = False


class ImportIn(BaseModel):
    csv: str
    already_adjusted: bool = False


@app.get("/api/stocks/{symbol}/corporate-actions")
def corporate_actions(symbol: str) -> list[dict[str, Any]]:
    from .engine import load_adjusted
    with SessionLocal() as s:
        _, acts = load_adjusted(s, symbol)
    return _jsonable_list(acts)


@app.post("/api/stocks/{symbol}/corporate-actions")
def add_corporate_action(symbol: str, a: CorporateActionIn, _: User = Depends(require_admin)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        row = CorporateAction(symbol=symbol, manual=True, **a.model_dump())
        s.add(row)
        s.flush()
        rid = row.id
    _reanalyze_quiet(symbol)
    return {"ok": True, "id": rid}


@app.put("/api/stocks/{symbol}/corporate-actions/{aid}")
def edit_corporate_action(symbol: str, aid: int, a: CorporateActionIn, _: User = Depends(require_admin)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        row = s.get(CorporateAction, aid)
        if not row or row.symbol != symbol:
            raise HTTPException(404, "not found")
        for k, v in a.model_dump().items():
            setattr(row, k, v)
        row.manual = True
    _reanalyze_quiet(symbol)
    return {"ok": True}


@app.delete("/api/stocks/{symbol}/corporate-actions/{aid}")
def delete_corporate_action(symbol: str, aid: int, _: User = Depends(require_admin)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        row = s.get(CorporateAction, aid)
        if row and row.symbol == symbol:
            s.delete(row)
    _reanalyze_quiet(symbol)
    return {"ok": True}


@app.post("/api/stocks/{symbol}/import")
def import_history(symbol: str, body: ImportIn, _: User = Depends(require_admin)) -> dict[str, Any]:
    if len(body.csv) > 5_000_000:
        raise HTTPException(413, "CSV too large")
    try:
        with SessionLocal.begin() as s:
            res = ingest.import_history_csv(s, symbol, body.csv, body.already_adjusted)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    _reanalyze_quiet(symbol)
    return res


def _reanalyze_quiet(symbol: str) -> None:
    try:
        with SessionLocal.begin() as s:
            eng.analyze_symbol(s, symbol)
    except Exception as exc:  # pragma: no cover - best effort
        log.warning("re-analysis failed for %s: %s", symbol, exc)


def _jsonable_list(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from .engine import _jsonable
    return _jsonable(rows)


def _tf(tf: str) -> str:
    t = (tf or "1D").strip()
    low = t.lower()
    if low in ("1m", "5m", "15m", "1h", "4h"):
        return low
    if low in ("1", "1min"):
        return "1m"
    if low in ("60", "60m"):
        return "1h"
    if low in ("240", "240m"):
        return "4h"
    return "1W" if low == "1w" else "1D"


@app.get("/api/stocks/{symbol}/candles")
def candles(symbol: str, tf: str = "1D", raw: bool = False) -> dict[str, Any]:
    with SessionLocal() as s:
        return eng._jsonable(eng.chart_data(s, symbol, _tf(tf), adjusted=not raw))


@app.get("/api/stocks/{symbol}/analysis")
def analysis(symbol: str, tf: str = "1D", u: User = Depends(current_user)) -> dict[str, Any]:
    t = _tf(tf)
    if t not in ("1D", "1W"):
        with SessionLocal.begin() as s:
            sec = s.get(Security, symbol)
            if not sec:
                raise HTTPException(404, "unknown symbol")
            r = eng.analyze_intraday(s, symbol, t)
        if r.get("error"):
            return {"symbol": symbol, "name": sec.name, "tf": t, "error": r["error"], "coverage": r.get("coverage")}
        rec = r["recommendation"]
        return eng._jsonable({**{k: r[k] for k in ("patterns", "levels", "liquidity", "trend", "recommendation", "coverage", "daily", "elapsed_ms", "time")},
                              "symbol": symbol, "name": sec.name, "tf": t, "date": str(r["date"]), "created_at": None,
                              "verdict": rec["original"]["verdict"], "score": rec["original"]["score"],
                              "verdict_analyst": rec["analyst"]["verdict"], "score_analyst": rec["analyst"]["score"],
                              "verdict_smc": rec["smc"]["verdict"], "score_smc": rec["smc"]["score"],
                              "logo": f"{CDN}cmt/{sec.logo_path}" if sec.logo_path else None, "sector": _sector_today(s, sec)})
    with SessionLocal() as s:
        a = accounts.view(s, u.uid, _latest(s, symbol))
        sec = s.get(Security, symbol)
        if not a:
            raise HTTPException(404, "No analysis yet")
        return {"symbol": symbol, "name": sec.name if sec else symbol, "tf": "1D", "sector": _sector_today(s, sec),
                "date": a.date.isoformat(), "created_at": a.created_at.isoformat(),
                "verdict": a.verdict, "score": a.score, "verdict_analyst": a.verdict_analyst, "score_analyst": a.score_analyst,
                "verdict_smc": a.verdict_smc, "score_smc": a.score_smc,
                "patterns": a.patterns, "levels": a.levels, "liquidity": a.liquidity,
                "trend": a.trend, "recommendation": a.recommendation,
                "logo": f"{CDN}cmt/{sec.logo_path}" if sec and sec.logo_path else None}


@app.get("/api/stocks/{symbol}/live")
def live_check(symbol: str, u: User = Depends(current_user)) -> dict[str, Any]:
    """The live price against the stored daily analysis' levels: which patterns and plans the session has already
    invalidated, hit or overtaken. {} when there is no live quote from a session after the analysis."""
    from .live_status import live_overlay
    with SessionLocal() as s:
        a = accounts.view(s, u.uid, _latest(s, symbol))
        if not a:
            return {}
        quote = live.quotes.get(symbol)
        out = live_overlay({"date": a.date.isoformat(), "recommendation": a.recommendation, "patterns": a.patterns}, quote)
    return out or {}


def _sector_today(s, sec: Security | None) -> dict[str, Any] | None:
    """The stock's S&P/CSE sector and its index today: the hand-set code, else the mapped one (sectors.py)."""
    from . import sectors
    from .db import SectorDaily
    if not sec:
        return None
    code = (sec.sector or "").upper() or sectors.sector_of(s, sec.symbol)
    if not code or code == sectors.OTHER:
        return None
    r = s.scalar(select(SectorDaily).where(SectorDaily.code == code).order_by(SectorDaily.date.desc()))
    return {"code": code, "name": r.name if r else sectors.name_of(code), "date": r.date.isoformat() if r else None,
            "value": r.value if r else None, "change_pct": r.change_pct if r else None, "mapped": not sec.sector}


class SectorIn(BaseModel):
    sector: str | None = None


@app.put("/api/stocks/{symbol}/sector")
def set_sector(symbol: str, body: SectorIn, _: User = Depends(require_admin)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        sec = s.get(Security, symbol)
        if not sec:
            raise HTTPException(404, "unknown symbol")
        sec.sector = (body.sector or "").strip().upper() or None
    return {"ok": True, "sector": body.sector}


@app.post("/api/stocks/{symbol}/intraday/backfill")
def intraday_backfill(symbol: str, u: User = Depends(current_user)) -> dict[str, Any]:
    from . import intraday
    with SessionLocal.begin() as s:
        sec = s.get(Security, symbol)
        if not sec:
            raise HTTPException(404, "unknown symbol")
        _require_tracked(s, u, symbol)
        daily = ingest.backfill_deep_history(s, sec)
        got = intraday.backfill_intraday(s, symbol, full=True)
    intraday.refresh_today(symbol, force=True)
    intraday._CACHE.clear()
    if daily.get("tv_bars"):
        with SessionLocal.begin() as s:
            eng.analyze_symbol(s, symbol)
    if not any(got.values()) and not daily.get("tv_bars"):
        raise HTTPException(502, "TradingView returned no bars (it may be switched off in settings, or unavailable)")
    return {"ok": True, "bars": got, "daily": daily}


@app.post("/api/stocks/{symbol}/analyze")
def reanalyze(symbol: str, u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        _require_tracked(s, u, symbol)
        r = eng.analyze_symbol(s, symbol)
    if not r:                                   # too little history (its download failed when it was added): fetch it now
        from . import setup_queue
        try:
            setup_queue.step_analyse(symbol)
        except Exception as exc:  # noqa: BLE001
            log.warning("re-analyse %s: %s", symbol, exc)
            raise HTTPException(503, "The database or the CSE is busy. Try again in a minute.") from exc
    with SessionLocal() as s:
        if accounts.latest_view(s, u.uid, symbol) is None:
            raise HTTPException(400, "Not enough price history to analyse yet.")
        v = accounts.latest_view(s, u.uid, symbol)
    return {"ok": True, **{k: getattr(v, k) for k in accounts.VERDICT_FIELDS}}


@app.get("/api/stocks/{symbol}/history")
def history(symbol: str, limit: int = 60) -> list[dict[str, Any]]:
    with SessionLocal() as s:
        rows = s.scalars(select(Analysis).where(Analysis.symbol == symbol).order_by(Analysis.date.desc()).limit(limit)).all()
        return [{"date": r.date.isoformat(), "verdict": r.verdict, "score": r.score,
                 "verdict_analyst": r.verdict_analyst, "score_analyst": r.score_analyst,
                 "verdict_smc": r.verdict_smc, "score_smc": r.score_smc} for r in rows]


# ---------------------------------------------------------------- fundamentals
class FundamentalIn(BaseModel):
    period_end: date
    period_type: str = "Q"
    revenue: float | None = None
    gross_profit: float | None = None
    operating_profit: float | None = None
    net_profit: float | None = None
    eps: float | None = None
    total_assets: float | None = None
    total_liabilities: float | None = None
    total_equity: float | None = None
    current_assets: float | None = None
    current_liabilities: float | None = None
    total_debt: float | None = None
    finance_cost: float | None = None
    operating_cash_flow: float | None = None
    dividend_per_share: float | None = None
    shares_outstanding: float | None = None
    one_off_income: float | None = None


def _report_period(r: FinancialReport) -> str | None:
    """The period a report covers (its own title first: CSE's date is sometimes the upload day)."""
    from .analysis.events import annual_year_end
    from .analysis.report_parser import period_from_title
    up = r.uploaded.date() if r.uploaded else None
    d = annual_year_end(r.title, r.period_date.date() if r.period_date else None, up) if r.kind == "annual" else period_from_title(r.title)[0]
    return (d or (r.period_date.date() if r.period_date else None)).isoformat() if (d or r.period_date) else None


def _next_reports(reports: list[FinancialReport]) -> dict[str, Any]:
    """When the next quarterly statements and the next annual report are expected (from this company's own history)."""
    from .analysis.events import annual_due, results_due
    from .analysis.report_parser import period_from_title
    today = date.today()
    pairs = [(pe, r.uploaded.date()) for r in reports if r.kind == "quarterly" and r.uploaded
             for pe in [period_from_title(r.title)[0]] if pe]
    ann = [(r.title, r.period_date.date() if r.period_date else None, r.uploaded.date() if r.uploaded else None)
           for r in reports if r.kind == "annual"]
    return {"quarterly": results_due(pairs, today), "annual": annual_due(ann, today)}


@app.get("/api/stocks/{symbol}/fundamentals")
def fundamentals(symbol: str) -> dict[str, Any]:
    from .analysis.fundamentals import summarize
    with SessionLocal() as s:
        sec = s.get(Security, symbol)
        if not sec:
            raise HTTPException(404, "unknown symbol")
        all_rows = [{c.name: getattr(r, c.name) for c in r.__table__.columns}
                    for r in s.scalars(select(Fundamental).where(Fundamental.symbol == symbol).order_by(Fundamental.period_end))]
        rows = [r for r in all_rows if not r.get("needs_review")]
        last = s.scalar(select(PriceDaily.close).where(PriceDaily.symbol == symbol).order_by(PriceDaily.date.desc()))
        from .analysis import valuation_inputs
        from .live import today_price
        live_px = today_price(symbol)                                   # today's last trade when the live feed has it, else the stored close
        corrected = valuation_inputs.inputs(s, symbol)
        summ = summarize(rows, live_px or last or 0, sec.info, sec.shares_issued, eng.market_valuation(s), corrected)
        summ["price_live"] = bool(live_px)
        tv = (corrected or {}).get("tv")                                # TradingView's ratios the statements never gave (display only)
        summ["tv_ratios"] = ({**tv, "as_of": str(tv["as_of"])} if tv else None)
        summ["quarterly_series"] = valuation_inputs.quarterly_series(s, symbol)
        summ["currency"] = "LKR"                                         # every amount on the Fundamentals tab
        summ["checked_quarters"] = valuation_inputs.quarterly_table(s, symbol)   # the Figures table: the figures the app actually uses
        # auto-extracted rows: their evidence, and the ones waiting for a check (not used in any score)
        summ["review"] = [r for r in all_rows if r.get("needs_review")][-12:]
        summ["auto"] = {str(r["period_end"]): {"source": r["source"], "detail": r.get("detail")} for r in all_rows if r["source"] != "manual"}
        summ["market_valuation"] = eng.market_valuation(s)
        reports = s.scalars(select(FinancialReport).where(FinancialReport.symbol == symbol).order_by(FinancialReport.period_date.desc())).all()
        summ["reports"] = [{"id": r.id, "kind": r.kind, "title": r.title, "url": CDN + r.path,
                            "period": _report_period(r), "filed": r.uploaded.date().isoformat() if r.uploaded else None}
                           for r in reports[:24]]
        summ["next_reports"] = _next_reports(reports)
        summ["beta"] = {"aspi": sec.beta_aspi, "spsl20": sec.beta_spsl}
        summ["name"] = sec.name
        return eng._jsonable(summ)


def _closing_quotes() -> dict[str, tuple] | None:
    """Today's closing prices, volumes and candles (close, volume, open, high, low, previous close) for the breakout close
    check (one trade-summary request), or None to use the stored closes."""
    from .cse_client import client, ms_to_local, now_local
    try:
        today = now_local().date()
        out = {}
        for r in client().trade_summary():
            if r.get("price") and r.get("lastTradedTime") and ms_to_local(r["lastTradedTime"]).date() == today:
                def f(k: str) -> float | None:
                    return float(r[k]) if r.get(k) else None
                out[r["symbol"]] = (float(r["price"]), r.get("sharevolume"), f("open"), f("high"), f("low"), f("previousClose"))
        return out or None
    except Exception as exc:  # noqa: BLE001
        log.warning("closing quotes: %s", exc)
        return None


def _des_price(s: Any, symbol: str) -> float | None:
    """Today's last trade when the live feed has it, else the newest stored close (as the Fundamentals endpoint)."""
    from .analysis.earnings import latest_price
    from .live import today_price
    px = today_price(symbol)
    if px:
        return px
    lp = latest_price(s, symbol)
    return lp["price"] if lp else None


@app.get("/api/stocks/{symbol}/cashflow")
def stock_cashflow(symbol: str) -> dict[str, Any]:
    """The three cash flows, free cash flow, their verdicts for this industry, the life-cycle stage and the history
    (display only)."""
    from .analysis import cashflow as CF
    from .analysis import valuation_inputs
    with SessionLocal() as s:
        vi = valuation_inputs.inputs(s, symbol) or {}
        profit = (vi.get("ttm") or {}).get("net_income")
        out = CF.reading(s, symbol, _des_price(s, symbol), profit)
        pend = s.scalar(select(func.count()).select_from(FinancialReport).where(FinancialReport.symbol == symbol, FinancialReport.kind == "quarterly",
                                                                              FinancialReport.cf_status.is_(None)))
        out["statements_unread"] = int(pend or 0)
        return eng._jsonable(out)


@app.get("/api/stocks/{symbol}/intrinsic")
def stock_intrinsic(symbol: str, erp: float | None = None, g1: float | None = None, tg: float | None = None,
                    beta: float | None = None) -> dict[str, Any]:
    """Intrinsic value per share with the model that suits the industry; erp / g1 / tg (percent) and beta are what-if
    overrides for this view only (never saved). Display only."""
    from .analysis.intrinsic import intrinsic
    o = {k: v for k, v in (("erp_pct", erp), ("g1_pct", g1), ("tg_pct", tg), ("beta", beta)) if v is not None}
    for k, v in o.items():
        lo, hi = {"erp_pct": (0.0, 20.0), "g1_pct": (-30.0, 50.0), "tg_pct": (-5.0, 15.0), "beta": (0.1, 3.0)}[k]
        if not lo <= v <= hi:
            raise HTTPException(422, f"{k} must be between {lo} and {hi}")
    with SessionLocal() as s:
        return eng._jsonable(intrinsic(s, symbol, o, _des_price(s, symbol)))


@app.post("/api/stocks/{symbol}/cashflow/read")
def read_cashflows(symbol: str, _: User = Depends(require_admin)) -> dict[str, Any]:
    """Read the cash flow pages of the stock's recent statements now (otherwise the nightly catch-up does it)."""
    from . import cashflow_data
    return cashflow_data.backfill([symbol], max_reads=12)


@app.post("/api/stocks/{symbol}/fundamentals")
def add_fundamentals(symbol: str, f: FundamentalIn, _: User = Depends(require_admin)) -> dict[str, Any]:
    if f.period_type not in ("Q", "FY"):
        raise HTTPException(400, "period_type must be Q or FY")
    with SessionLocal.begin() as s:
        row = s.scalar(select(Fundamental).where(Fundamental.symbol == symbol, Fundamental.period_end == f.period_end,
                                                 Fundamental.period_type == f.period_type)) or Fundamental(symbol=symbol)
        for k, v in f.model_dump().items():
            setattr(row, k, v)
        row.source = "manual"
        s.add(row)
    with SessionLocal.begin() as s:
        eng.analyze_symbol(s, symbol)
    return {"ok": True}


@app.post("/api/stocks/{symbol}/fundamentals/{fid}/confirm")
def confirm_fundamental(symbol: str, fid: int, _: User = Depends(require_admin)) -> dict[str, Any]:
    """Accept an auto-extracted row after checking it against the PDF: it is then used in the scores."""
    with SessionLocal.begin() as s:
        row = s.get(Fundamental, fid)
        if not row or row.symbol != symbol:
            raise HTTPException(404, "not found")
        row.needs_review = False
        row.detail = {**(row.detail or {}), "confirmed": True}
    with SessionLocal.begin() as s:
        eng.analyze_symbol(s, symbol)
    return {"ok": True}


@app.post("/api/stocks/{symbol}/fundamentals/extract")
def extract_fundamentals(symbol: str, _: User = Depends(require_admin)) -> dict[str, Any]:
    """Re-read the newest quarterly statements (downloads each PDF again)."""
    with SessionLocal.begin() as s:
        if not s.get(Security, symbol):
            raise HTTPException(404, "unknown symbol")
        ingest.sync_reports(s, symbol)
        s.flush()
        got = ingest.sync_report_figures(s, symbol, force=True)
    with SessionLocal.begin() as s:
        eng.analyze_symbol(s, symbol)
    return {"ok": True, **got}


@app.delete("/api/stocks/{symbol}/fundamentals/{fid}")
def del_fundamental(symbol: str, fid: int, _: User = Depends(require_admin)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        row = s.get(Fundamental, fid)
        if row and row.symbol == symbol:
            s.delete(row)
    return {"ok": True}


@app.get("/api/stocks/{symbol}/events")
def stock_events(symbol: str, tf: str = "1D") -> dict[str, Any]:
    """The event layer for the chart: the stock's own events and market events routed to it, each with the move that
    followed against the ASPI and what usually follows (event_lens; display only, never scored)."""
    from . import event_lens
    with SessionLocal() as s:
        return eng._jsonable(event_lens.marks(s, symbol, tf))


@app.get("/api/lab/routed")
def routed_study_view() -> dict[str, Any]:
    """Quant Lab › Routed events: does the event layer's routing call the direction, out of sample?"""
    from . import routed_study
    return {"result": routed_study.saved(), "running": routed_study.state["running"], "error": routed_study.state["error"]}


@app.post("/api/lab/routed/run")
def routed_study_run(_: User = Depends(require_admin)) -> dict[str, Any]:
    from . import routed_study
    return {"started": routed_study.run_async()}


@app.get("/api/stocks/{symbol}/levels")
def stock_levels(symbol: str) -> dict[str, Any]:
    """The breakout watcher's levels for a stock (CSE or GLB) and what they did today and lately: for the stock page banner
    and the chart's watched levels."""
    from datetime import timedelta
    from .db import BreakoutEvent, LevelBook
    from .cse_client import now_local
    from .live import today_price
    with SessionLocal() as s:
        b = s.get(LevelBook, symbol)
        since = now_local().date() - timedelta(days=10)
        ev = list(s.scalars(select(BreakoutEvent).where(BreakoutEvent.symbol == symbol, BreakoutEvent.day >= since)
                            .order_by(BreakoutEvent.at.desc()).limit(30)))
        price = today_price(symbol) if b is None or b.market == "cse" else None
        if b is not None and price is None and b.market == "glb":
            from . import globalstocks as gx
            price = (gx._quotes["rows"].get(symbol) or {}).get("close")
        lv = []
        for x in (b.levels or []) if b else []:
            dist = ((x["price"] - price) / price * 100) if price else None
            lv.append({**x, "distance_pct": dist, "distance_atr": (abs(x["price"] - price) / b.atr) if price and b.atr else None,
                       "broken": (price >= x["price"]) if (price and x["dir"] == "up") else (price <= x["price"]) if price else None})
        return eng._jsonable({"symbol": symbol, "market": b.market if b else None, "date": b.date if b else None, "atr": b.atr if b else None,
                              "avg_vol": b.avg_vol if b else None, "source": b.source if b else None, "price": price, "levels": lv,
                              "events": [{"id": e.id, "stage": e.stage, "dir": e.direction, "scenario": e.scenario, "kind": e.kind, "name": e.name,
                                          "level": e.level, "price": e.price, "rvol": e.rvol, "volume_ok": e.volume_ok, "priority": e.priority,
                                          "day": e.day, "at": e.at.isoformat(timespec="minutes") + "Z", "r5": e.r5, "data": e.data} for e in ev]})


@app.get("/api/breakouts")
def breakouts_recent(days: int = 5) -> dict[str, Any]:
    """Recent breakout / structure events across the watched stocks (newest first)."""
    from datetime import timedelta
    from .db import BreakoutEvent
    from .cse_client import now_local
    since = now_local().date() - timedelta(days=max(1, min(days, 60)))
    with SessionLocal() as s:
        rows = list(s.scalars(select(BreakoutEvent).where(BreakoutEvent.day >= since).order_by(BreakoutEvent.at.desc()).limit(300)))
    return eng._jsonable({"events": [{"id": e.id, "symbol": e.symbol, "market": e.market, "stage": e.stage, "dir": e.direction, "scenario": e.scenario,
                                      "kind": e.kind, "name": e.name, "level": e.level, "price": e.price, "rvol": e.rvol, "priority": e.priority,
                                      "day": e.day, "at": e.at.isoformat(timespec="minutes") + "Z", "r1": e.r1, "r5": e.r5, "r20": e.r20}
                                     for e in rows]})


@app.get("/api/lab/breakouts")
def breakout_study_view() -> dict[str, Any]:
    """Quant Lab › Breakouts: does a break with a volume spike lead anywhere on the CSE, and how the live alerts went."""
    from .breakouts import study
    return {"result": study.saved(), "running": study.state["running"], "error": study.state["error"],
            "live": study.live_record()}


@app.post("/api/lab/breakouts/run")
def breakout_study_run(_: User = Depends(require_admin)) -> dict[str, Any]:
    from .breakouts import study
    return {"started": study.run_async()}


@app.get("/api/lab/value")
def value_study_view() -> dict[str, Any]:
    """Quant Lab › Value: do the intrinsic value and the cash flow readings pick stocks that then beat the ASPI?"""
    from . import value_study
    return {"result": value_study.saved(), "running": value_study.state["running"], "error": value_study.state["error"]}


@app.post("/api/lab/value/run")
def value_study_run(_: User = Depends(require_admin)) -> dict[str, Any]:
    from . import value_study
    return {"started": value_study.run_async()}


@app.get("/api/policy")
def policy_list(days: int = 60) -> list[dict[str, Any]]:
    """Laws, budget measures and regulations read from the headlines, with the industries / companies they hit."""
    from . import policy
    with SessionLocal() as s:
        return eng._jsonable(policy.view(s, max(1, min(days, 730))))


class PolicyFix(BaseModel):
    status: str | None = None                    # hidden | confirmed | auto
    target: dict[str, Any] | None = None         # {industry | symbol, dir?: up|down|unknown, removed?: bool}


@app.put("/api/policy/{pid}")
def policy_fix(pid: str, body: PolicyFix, _: User = Depends(require_admin)) -> dict[str, Any]:
    """A correction from the chart: hide the event, or set a target's direction, add or remove a stock / industry.
    Corrections are marked `by: you` and win over the rules and Claude's reading."""
    from . import event_lens
    from .db import PolicyEvent
    with SessionLocal.begin() as s:
        e = s.get(PolicyEvent, pid)
        if e is None:
            raise HTTPException(404, "unknown event")
        if body.status in ("hidden", "confirmed", "auto"):
            e.status = body.status
        if body.target and (body.target.get("industry") or body.target.get("symbol")):
            key = ("industry", body.target["industry"]) if body.target.get("industry") else ("symbol", body.target["symbol"])
            ts = [t for t in (e.targets or []) if t.get(key[0]) != key[1]]
            old = next((t for t in (e.targets or []) if t.get(key[0]) == key[1]), {})
            ts.insert(0, {key[0]: key[1], "dir": body.target.get("dir", old.get("dir", "unknown")), "why": old.get("why") or "added by you",
                          "by": "you", **({"removed": True} if body.target.get("removed") else {})})
            e.targets = ts
    event_lens.forget()
    return {"ok": True}


@app.get("/api/stocks/{symbol}/catalysts")
def catalysts_view(symbol: str) -> dict[str, Any]:
    """News, results and events for one stock, with the scorecard (evidence beside the engines)."""
    from . import catalysts, news_feeds
    with SessionLocal() as s:
        if not s.get(Security, symbol):
            raise HTTPException(404, "unknown symbol")
        news_feeds.refresh_async(ingest.watchlist_symbols(s))
        adj, _ = eng.load_adjusted(s, symbol)
        md = eng.load_market(s)
        c = catalysts.build(s, symbol, adj["close"] if not adj.empty else adj, md["aspi"] if "aspi" in md else None)
    return eng._jsonable(c)


@app.get("/api/market/headlines")
def market_headlines(limit: int = 40, u: User = Depends(current_user)) -> list[dict[str, Any]]:
    from . import news_feeds
    from .db import Headline
    with SessionLocal() as s:
        news_feeds.refresh_async(ingest.watchlist_symbols(s))
        mine = accounts.user_symbols(s, u.uid)
        rows = s.scalars(select(Headline).where(Headline.kind.is_(None) | Headline.kind.in_(("local", "company")))
                         .order_by(Headline.published.desc()).limit(limit)).all()
        return eng._jsonable([_headline_row(h, mine) for h in rows])


def _headline_row(h, mine: set[str]) -> dict[str, Any]:
    llm = h.llm or {}
    about = [c["symbol"] for c in llm.get("companies") or [] if c.get("about") == "primary"] if llm.get("by") else (h.symbols or [])
    return {"source": h.outlet or h.source, "title": h.title, "link": h.link, "published": h.published, "kind": h.kind or "local",
            "symbols": [x for x in about if x in mine], "tone": h.tone, "read_by": "Claude" if llm.get("by") else "keywords",
            "category": llm.get("category"), "theme": llm.get("macro_theme"), "sl_market_tone": llm.get("sl_market_tone"),
            "reason": llm.get("reason")}


@app.get("/api/stocks/{symbol}/announcements")
def announcements(symbol: str, limit: int = 40) -> list[dict[str, Any]]:
    with SessionLocal() as s:
        rows = s.scalars(select(Announcement).where(Announcement.symbol == symbol).order_by(Announcement.date.desc()).limit(limit)).all()
        return [{"id": a.id, "date": a.date.isoformat() if a.date else None, "title": a.title, "body": a.body,
                 "category": a.category, "sentiment": a.sentiment, "materiality": a.materiality} for a in rows]


# ============================================================================ live quotes (SSE)
@app.get("/api/live")
async def live_stream(request: Request, symbols: str = "", _: User = Depends(current_user)) -> StreamingResponse:
    wanted = {x for x in symbols.split(",") if x}

    async def gen():
        live.subscribers += 1
        try:
            last_v = -1
            while not await request.is_disconnected():
                if live.version != last_v and live.quotes:
                    last_v = live.version
                    data = {k: v for k, v in live.quotes.items() if not wanted or k in wanted}
                    payload = {"open": market_open(cached_only=True), "updated": live.updated.isoformat() if live.updated else None, "quotes": data}
                    yield f"data: {json.dumps(payload)}\n\n"
                if not await live.wait_update(20):
                    yield ": keepalive\n\n"
        finally:
            live.subscribers -= 1

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ============================================================================ market, positions, prefs, jobs
@app.get("/api/market")
def market(u: User = Depends(current_user)) -> dict[str, Any]:
    from .analysis.market import market_regime
    with SessionLocal() as s:
        rows = s.scalars(select(MarketDaily).order_by(MarketDaily.date)).all()
        md = eng.load_market(s)
        from .db import SectorDaily
        last_d = s.scalar(select(SectorDaily.date).order_by(SectorDaily.date.desc()))
        sectors = s.scalars(select(SectorDaily).where(SectorDaily.date == last_d).order_by(SectorDaily.change_pct.desc())).all() if last_d else []
        mine: dict[str, list[str]] = {}
        wl = set(ingest.watchlist_symbols(s, u.uid))
        from . import sectors as cse_sectors
        sector_of = cse_sectors.lookup(s)                               # the hand-set code first, else the mapped one
        for sym in sorted(wl):
            code = sector_of.get(sym)
            if code and code != cse_sectors.OTHER:
                mine.setdefault(code, []).append(sym)
    return eng._jsonable({"regime": market_regime(md), "open": market_open(),
                          "series": [{"time": r.date.isoformat(), "aspi": r.aspi, "spsl20": r.spsl20, "turnover": r.turnover,
                                      "advancers": r.advancers, "decliners": r.decliners, "foreign_buy": r.foreign_buy,
                                      "foreign_sell": r.foreign_sell, "foreign_trades": r.foreign_trades,
                                      "per": r.per, "pbv": r.pbv, "dy": r.dy, "market_cap": r.market_cap} for r in rows],
                          "sectors": {"date": last_d.isoformat() if last_d else None,
                                      "rows": [{"code": x.code, "name": x.name, "index_name": x.index_name, "value": x.value, "change": x.change,
                                                "change_pct": x.change_pct, "turnover": x.turnover, "trades": x.trades,
                                                "watchlist": mine.get(x.code, [])}
                                               for x in sectors]},
                          "movers": live.refresh_movers()})


@app.get("/api/regime")
def regime() -> dict[str, Any]:
    """Market banner: ASPI vs its 100 / 200-day averages and breadth (from the SCR ranking). Description only."""
    from . import macro
    from .analysis.market import regime_banner
    with SessionLocal() as s:
        md = eng.load_market(s)
        try:
            overnight = macro.overnight_note(s)
        except Exception as exc:  # noqa: BLE001 - the banner must load without world data
            log.warning("overnight note: %s", exc)
            overnight = None
    run = screener.latest()
    return eng._jsonable({**regime_banner(md, (run or {}).get("meta", {}).get("breadth_above50")), "overnight": overnight})


@app.get("/api/world")
def world(u: User = Depends(current_user)) -> dict[str, Any]:
    """World series with their measured link to the ASPI, the overnight note, world / economy headlines, the state of
    each news source, and the headline reader's usage. Description only: no score uses any of it."""
    from . import macro, news_feeds, news_llm
    from .db import Headline, Preference
    lk = macro.links()
    with SessionLocal() as s:
        snap = macro.snapshot(s, spark=60)
        rows = s.scalars(select(Headline).where(Headline.kind.in_(("global", "macro"))).order_by(Headline.published.desc()).limit(30)).all()
        seen, news = set(), []
        for h in rows:                                   # the same story from several outlets once
            if (h.cluster or h.id) in seen:
                continue
            seen.add(h.cluster or h.id)
            news.append(_headline_row(h, set()) | {"theme": (h.llm or {}).get("macro_theme") or news_feeds.macro_theme(h.title)})
        usage = s.get(Preference, news_llm.USAGE_KEY)
        series = [{"code": k, **v, "link": (lk.get("series") or {}).get(k, {}).get("verdict_text"),
                   "verdict": (lk.get("series") or {}).get(k, {}).get("verdict")} for k, v in snap.items()]
        return eng._jsonable({"series": series, "overnight": macro.overnight_note(s, snap, lk), "news": news[:20],
                              "study": {"date": lk.get("date"), "period": lk.get("period"), "events": lk.get("events")},
                              "feeds": news_feeds.feed_status(s), "reader": {"enabled": bool(news_llm.cfg()["enabled"]), "model": news_llm.cfg()["model"],
                                                                              "usage": usage.value if usage else None},
                              "news_tone": macro.news_tone(s)})


@app.get("/api/screener")
def screener_view(u: User = Depends(current_user)) -> dict[str, Any]:
    run = screener.latest(u.uid)
    if run and run.get("rows"):
        earn = _earnings_bulk()
        run = {**run, "rows": [{**r, "earn": earn.get(r["symbol"])} for r in run["rows"]]}
    return eng._jsonable({"run": run, "progress": dict(screener.progress), "enabled": screener.cfg().get("enabled", True)})


@app.post("/api/screener/run")
def screener_run(full: bool = False, _: User = Depends(require_admin)) -> dict[str, Any]:
    if screener.progress["running"]:
        return {"started": False, "message": "already running"}
    threading.Thread(target=screener.run, kwargs={"force_universe": full}, daemon=True, name="screener").start()
    return {"started": True}


@app.get("/api/journal")
def journal_view(u: User = Depends(current_user)) -> dict[str, Any]:
    """The calls the engines made on the caller's stocks (watchlist and holdings)."""
    with SessionLocal() as s:
        return eng._jsonable(journal.summary(s, symbols=accounts.user_symbols(s, u.uid)))


class PositionIn(BaseModel):
    symbol: str
    entry_date: date
    entry_price: float
    quantity: int
    stop: float | None = None
    target: float | None = None
    notes: str | None = None


class PositionClose(BaseModel):
    exit_date: date
    exit_price: float
    quantity: int | None = None        # fewer than you hold = a partial sell (the rest stays open)
    review: str | None = None          # optional "what went right / wrong", saved as a note tagged review


class PositionEdit(BaseModel):
    """Fields left out are unchanged; stop / target / notes can be set to null to clear them."""
    entry_date: date | None = None
    entry_price: float | None = None
    quantity: int | None = None
    stop: float | None = None
    target: float | None = None
    notes: str | None = None
    exit_date: date | None = None      # closed positions only
    exit_price: float | None = None


@app.get("/api/positions")
def positions(u: User = Depends(current_user)) -> list[dict[str, Any]]:
    return _positions(u.uid)


@app.get("/api/portfolio")
def portfolio_view(u: User = Depends(current_user)) -> dict[str, Any]:
    """Totals for the Positions page: P/L after fees, risk to stops vs capital, concentration."""
    from . import portfolio
    rows = _positions(u.uid)
    with SessionLocal() as s:
        sectors = {x.symbol: x.sector for x in s.scalars(select(Security))}
        from . import listed_meta
        kinds = listed_meta.lookup(s)
    for p in rows:
        p["sector"] = sectors.get(p["symbol"]) or kinds.get(p["symbol"], {}).get("sector")      # CSE index code, else TradingView's sector
        p["stop_used"] = p.get("stop") or ((p.get("review") or {}).get("suggested_stop"))
    return eng._jsonable(portfolio.summarize(rows, settings()["risk"].get("capital_lkr"), settings()["costs"]["brokerage_pct_per_side"]))


@app.post("/api/telegram/test")
def telegram_test(_: User = Depends(require_admin)) -> dict[str, Any]:
    if not telegram_bot.enabled():
        raise HTTPException(400, "Telegram isn't set up: add TELEGRAM_TOKEN and TELEGRAM_CHAT_ID to backend/.env (see the README), then restart.")
    telegram_bot.send_text("✅ CSE Advisor test message: alerts and the evening digest will arrive here.")
    return {"ok": True}


_EXIT_CACHE: dict[tuple[str, Any], list[dict[str, Any]]] = {}


def _exit_warnings(s, symbol: str, a: Analysis | None) -> list[dict[str, Any]]:
    """'Consider trimming' notes for a held stock (information only; see portfolio.exit_warnings). They change only with a
    new evening analysis, so they are kept per (stock, analysis): loading years of prices for every row on every page load
    made PORT slow (25 Nov 2026)."""
    key = (symbol, getattr(a, "id", None))
    if key in _EXIT_CACHE:
        return _EXIT_CACHE[key]
    if len(_EXIT_CACHE) > 500:
        _EXIT_CACHE.clear()
    _EXIT_CACHE[key] = out = _exit_warnings_now(s, symbol, a)
    return out


def _exit_warnings_now(s, symbol: str, a: Analysis | None) -> list[dict[str, Any]]:
    try:
        adj, _ = eng.load_adjusted(s, symbol)
        cl = adj["close"]
        te = portfolio.trend_exit(cl.to_numpy()[-2:], cl.ewm(span=50, adjust=False, min_periods=50).mean().to_numpy()[-2:])
        return portfolio.exit_warnings(a.patterns if a else [], te)
    except Exception as exc:  # noqa: BLE001
        log.warning("exit warnings %s: %s", symbol, exc)
        return []


# The PORT page asks for /api/positions and /api/portfolio together; both are built from these rows, so one build is shared
# for a few seconds. Any change to the account's positions, or a finished review, clears it.
_POS_MEMO: dict[str, tuple[float, list[dict[str, Any]], tuple]] = {}
_POS_LOCKS: dict[str, threading.Lock] = {}
_POS_TTL = 10.0


def _forget_positions(uid: str, *_: Any) -> None:
    _POS_MEMO.pop(uid, None)


review_queue.listeners.append(_forget_positions)


def _positions(uid: str) -> list[dict[str, Any]]:
    import copy
    import time
    with SessionLocal() as s:            # a cheap fingerprint: any add / delete / edit / sale made anywhere (account deletion too) changes it
        fp = tuple(s.execute(select(func.count(), func.max(Position.id), func.sum(Position.quantity), func.sum(Position.entry_price),
                                    func.sum(func.coalesce(Position.exit_price, 0)), func.sum(Position.closed.cast(Integer)))
                             .where(Position.user_id == uid)).one())
        fp += (s.scalar(select(func.max(Analysis.id))), s.scalar(select(func.max(CorporateAction.id))),     # a new analysis or corporate action
               s.scalar(select(func.max(PositionReview.created_at)).where(PositionReview.user_id == uid)))  # or a finished review
    lock = _POS_LOCKS.setdefault(uid, threading.Lock())
    with lock:
        hit = _POS_MEMO.get(uid)
        if hit and hit[2] == fp and time.monotonic() - hit[0] < _POS_TTL:
            return copy.deepcopy(hit[1])
        rows = _positions_now(uid)
        _POS_MEMO[uid] = (time.monotonic(), rows, fp)
        return copy.deepcopy(rows)


def _positions_now(uid: str) -> list[dict[str, Any]]:
    pending = set(review_queue.busy(uid))
    with SessionLocal() as s:
        acked = accounts.get_pref(s, uid, position_ops.ACK_KEY) or {}
        views: dict[str, Any] = {}
        out = []
        for p in s.scalars(select(Position).where(Position.user_id == uid).order_by(Position.closed, Position.entry_date.desc())):
            if p.closed:                       # a sold position needs no analysis (the stored one is large JSON)
                a = None
            else:
                if p.symbol not in views:      # ... and for open ones it is read once per stock, not once per lot
                    views[p.symbol] = accounts.view(s, uid, _latest(s, p.symbol))
                a = views[p.symbol]
            q = live.quotes.get(p.symbol)
            ro, ra = split_engines(a.recommendation if a else None)
            price = q["close"] if q else (ro.get("close") if a else None)
            out.append({**{c.name: getattr(p, c.name) for c in p.__table__.columns if c.name != "user_id"},
                        "price": price, "review": ro.get("position_review") if a else None,
                        "review_analyst": (ra or {}).get("position_review"),
                        "review_smc": ((a.recommendation or {}).get("smc") or {}).get("position_review") if a else None,
                        "verdict": a.verdict if a else None, "verdict_analyst": a.verdict_analyst if a else None,
                        "verdict_smc": a.verdict_smc if a else None,
                        "warnings": [] if p.closed else _exit_warnings(s, p.symbol, a),
                        "corp_since_entry": position_ops.corp_hints(s, p, acked.get(str(p.id), [])),
                        "review_updating": (not p.closed) and p.symbol in pending})
        return eng._jsonable(out)


def _review_later(uid: str, symbol: str) -> None:
    """HOLD / TRIM / SELL for this position, worked out in the background (review_queue); the page refreshes itself."""
    _forget_positions(uid)
    review_queue.queue_review(uid, symbol, SessionLocal)


@app.post("/api/positions")
def add_position(p: PositionIn, u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        if not s.get(Security, p.symbol):
            raise HTTPException(400, "Add the stock to the watchlist first")
        n = s.scalar(select(func.count()).select_from(Position).where(Position.user_id == u.uid)) or 0
        if not u.admin and n >= _cap("max_positions", 200):
            raise HTTPException(400, "You have too many positions recorded. Delete old closed ones first.")
        same = s.scalar(select(Position.id).where(Position.user_id == u.uid, Position.symbol == p.symbol, Position.closed.is_(False),
                                                  Position.entry_date == p.entry_date, Position.entry_price == p.entry_price,
                                                  Position.quantity == p.quantity))
        if same is not None:            # a second press of Add (25 Nov 2026: one buy recorded three times)
            raise HTTPException(400, "This exact position is already recorded: edit it instead of adding it again.")
        s.add(Position(user_id=u.uid, **p.model_dump()))
    _review_later(u.uid, p.symbol)
    return {"ok": True, "review": "updating"}


def _own_position(s, u: User, pid: int) -> Position:
    p = s.get(Position, pid)
    if not p or p.user_id != u.uid:
        raise HTTPException(404, "not found")
    return p


@app.get("/api/costs")
def costs(_: User = Depends(current_user)) -> dict[str, Any]:
    """The all-in fee per side and how it splits (for the close dialog and the add form); the parts always add up to the rate."""
    return position_ops.fee_breakdown()


@app.put("/api/positions/{pid}")
def edit_position(pid: int, e: PositionEdit, u: User = Depends(current_user)) -> dict[str, Any]:
    """Correct a recorded position (open or closed). Only the fields sent change; stop / target / notes may be cleared with null."""
    sent = e.model_fields_set
    changes = {k: getattr(e, k) for k in sent}
    for k in ("entry_date", "entry_price", "quantity"):          # these can't be cleared
        if k in changes and changes[k] is None:
            del changes[k]
    with SessionLocal.begin() as s:
        p = _own_position(s, u, pid)
        try:
            position_ops.apply_edit(p, changes)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if "quantity" in changes or "entry_price" in changes:       # you have dealt with any split / bonus note for it
            position_ops.acknowledge(s, p)
        sym = p.symbol
    _review_later(u.uid, sym)
    return {"ok": True, "review": "updating"}


@app.post("/api/positions/{pid}/corp-ack")
def acknowledge_corp(pid: int, u: User = Depends(current_user)) -> dict[str, Any]:
    """Dismiss the "a split / bonus / rights issue happened after you bought" note for a position."""
    with SessionLocal.begin() as s:
        n = position_ops.acknowledge(s, _own_position(s, u, pid))
    _forget_positions(u.uid)
    return {"ok": True, "dismissed": n}


@app.post("/api/positions/{pid}/close")
def close_position(pid: int, c: PositionClose, u: User = Depends(current_user)) -> dict[str, Any]:
    """Sell a position, or part of it (`quantity` below what you hold: the sold shares become a closed position of their own)."""
    with SessionLocal.begin() as s:
        p = _own_position(s, u, pid)
        before = p.quantity
        try:
            done = position_ops.close_position(s, p, c.exit_date, c.exit_price, c.quantity)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        sym, remaining = p.symbol, (0 if p.closed else p.quantity)
        if c.review and c.review.strip():            # "what went right / wrong" becomes a note tagged review
            s.add(Note(user_id=u.uid, symbol=sym, position_id=done.id, body=c.review.strip()[:alerts_api.MAX_BODY], tags=["review"]))
    _review_later(u.uid, sym)
    return {"ok": True, "sold": before - remaining, "remaining": remaining, "review": "updating"}


def _delete_positions(s, uid: str, rows: list[Position]) -> set[str]:
    """Delete these positions; their notes stay, on the stock. Returns the stocks still held afterwards among those touched.
    A stock no longer held loses its position review here and now (a quick delete, no analysis)."""
    ids = [p.id for p in rows]
    syms = {p.symbol for p in rows}
    if ids:
        for n in s.scalars(select(Note).where(Note.user_id == uid, Note.position_id.in_(ids))):
            n.position_id = None
        for p in rows:
            s.delete(p)
        s.flush()
    still = {sym for sym in syms if accounts.open_position(s, uid, sym) is not None}
    gone = syms - still
    if gone:
        for rv in s.scalars(select(PositionReview).where(PositionReview.user_id == uid, PositionReview.symbol.in_(gone))):
            s.delete(rv)
    return still


@app.delete("/api/positions/{pid}")
def delete_position(pid: int, u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        still = _delete_positions(s, u.uid, [_own_position(s, u, pid)])
    _forget_positions(u.uid)
    for sym in still:                     # another lot of the same stock is still open: its review is redone
        review_queue.queue_review(u.uid, sym, SessionLocal)
    return {"ok": True, "review": "updating" if still else None}


@app.delete("/api/positions")
def delete_positions(scope: str = Query("all", pattern="^(open|closed|all)$"), u: User = Depends(current_user)) -> dict[str, Any]:
    """Delete many positions at once: the open ones, the closed ones, or all (to start the portfolio again)."""
    with SessionLocal.begin() as s:
        q = select(Position).where(Position.user_id == u.uid)
        if scope != "all":
            q = q.where(Position.closed.is_(scope == "closed"))
        rows = list(s.scalars(q))
        still = _delete_positions(s, u.uid, rows)
    _forget_positions(u.uid)
    for sym in still:
        review_queue.queue_review(u.uid, sym, SessionLocal)
    return {"ok": True, "deleted": len(rows)}


@app.get("/api/catalog")
def catalog() -> dict[str, Any]:
    return {"patterns": pattern_catalog(), "default_display": settings()["patterns"]["default_display"]}


@app.get("/api/prefs/{key}")
def get_pref(key: str, u: User = Depends(current_user)) -> Any:
    with SessionLocal() as s:
        return accounts.get_pref(s, u.uid, key)


@app.put("/api/prefs/{key}")
async def put_pref(key: str, request: Request, u: User = Depends(current_user)) -> dict[str, Any]:
    if len(key) > 100:
        raise HTTPException(400, "key too long")
    body = await request.body()
    if len(body) > 200_000:
        raise HTTPException(413, "preference too large")
    value = json.loads(body or b"null")

    def save() -> None:
        with SessionLocal.begin() as s:
            accounts.put_pref(s, u.uid, key, value)
    await asyncio.to_thread(save)
    return {"ok": True}


@app.post("/api/jobs/eod")
def trigger_eod(_: User = Depends(require_admin)) -> dict[str, Any]:
    threading.Thread(target=jobs.run_eod, kwargs={"notify": True}, daemon=True).start()
    return {"started": True}


@app.get("/api/health")
def data_health(u: User = Depends(current_user)) -> dict[str, Any]:
    """Is the data current? As-of dates per source against the last finished session, the last evening run and which of its
    steps failed. Anyone signed in sees the state; only the admin sees the details."""
    from . import health
    from .cse_client import now_local
    now = now_local().replace(tzinfo=None)
    with SessionLocal() as s:
        return eng._jsonable(health.health(s, now, jobs.last_trading_day(now_local()), running=jobs._lock.locked(), admin=u.admin))


@app.get("/api/status")
def status(u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        runs = s.scalars(select(JobRun).order_by(JobRun.started_at.desc()).limit(5)).all()
    # job messages list every account's stocks: only the admin sees them
    return {"market_open": market_open(), "telegram": telegram_bot.enabled(), "admin": u.admin, "auth": auth.enabled(),
            "live_updated": live.updated.isoformat() if live.updated else None,
            "jobs": [{"job": r.job, "date": r.run_date.isoformat(), "ok": r.ok, "at": r.started_at.isoformat(),
                      "message": r.message if u.admin else None} for r in runs],
            "settings": {"capital": settings()["risk"]["capital_lkr"], "risk_pct": settings()["risk"]["risk_per_trade_pct"],
                         "fees_pct": settings()["costs"]["brokerage_pct_per_side"], "weights": settings()["weights"]}}


# ============================================================================ Firebase sign-in helper
# The sign-in pop-up / redirect runs on the app's own domain (authDomain = this host) so it works in Safari and in
# home-screen apps, which block the third-party storage the default <project>.firebaseapp.com helper needs. Firebase
# Hosting serves /__/auth/* by itself; anywhere else (this server) it is proxied to the project's firebaseapp.com.
_AUTH_PATHS = {"auth/handler", "auth/handler.js", "auth/iframe", "auth/iframe.js", "auth/experiments.js", "firebase/init.json"}


@app.get("/__/{path:path}")
def firebase_helper(path: str, request: Request) -> Response:
    pid = auth.project_id()
    if not pid or path not in _AUTH_PATHS:
        raise HTTPException(404, "not found")
    import httpx
    try:
        r = httpx.get(f"https://{pid}.firebaseapp.com/__/{path}", params=dict(request.query_params), timeout=15,
                      headers={"user-agent": request.headers.get("user-agent", "cse-advisor")})
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Sign-in helper unavailable") from exc
    keep = {k: v for k, v in r.headers.items() if k.lower() in ("content-type", "cache-control", "content-security-policy",
                                                                 "x-frame-options", "cross-origin-opener-policy")}
    return Response(content=r.content, status_code=r.status_code, headers=keep)


# ============================================================================ frontend
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = FRONTEND_DIST / path
        fresh = {"Cache-Control": "no-cache"}        # the page and the service worker are re-checked on every load, so an update shows at once (the /assets files carry a hash in their name)
        if path and f.is_file():
            return FileResponse(f, headers=fresh)
        return FileResponse(FRONTEND_DIST / "index.html", headers=fresh)


def run() -> None:
    import uvicorn
    host = env("HOST", "127.0.0.1")
    # Without sign-in (no FIREBASE_PROJECT_ID) anyone who can reach the server can use and change everything, so it
    # listens on this PC only. To open it to a network, switch sign-in on (README: Accounts), or set ALLOW_NO_AUTH=1
    # for a trusted home network.
    if not auth.enabled() and host not in ("127.0.0.1", "localhost", "::1") and env("ALLOW_NO_AUTH") != "1":
        raise SystemExit(f"HOST={host} without sign-in would expose the app to the network. Set FIREBASE_PROJECT_ID "
                         "(README: Accounts) or ALLOW_NO_AUTH=1 on a trusted network.")
    if auth.enabled():
        log.info("sign-in ON (Firebase project %s); admins: %s", auth.project_id(), ", ".join(sorted(auth.admin_emails())) or "none set")
    uvicorn.run("cse_advisor.main:app", host=host, port=int(env("PORT", "8000")), reload=False,
                proxy_headers=True, forwarded_allow_ips=env("FORWARDED_ALLOW_IPS", "127.0.0.1"))


if __name__ == "__main__":
    run()
