"""Is the data current? One answer for the footer strip, the home-page banner and the Health panel.

Each stored source is compared with the last finished session (jobs.last_trading_day). A session the CSE did not hold
(a holiday, recorded by jobs.ensure_fresh) is not expected, so it never shows as stale. The last evening run's per-step
record (jobs._Steps) says which step failed; a run that finished but had a failed step is "partial", not OK.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import Analysis, Headline, JobRun, MacroDaily, MarketDaily, PriceDaily, ScreenerRun, SectorDaily

# how old a source may be before it is called stale, in days past the session (calendar days for the slower ones)
WORLD_MAX_AGE_DAYS = 3
HEADLINES_MAX_AGE_HOURS = 36


def prev_weekday(d: date) -> date:
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def _message(r: JobRun | None) -> dict[str, Any]:
    if r is None or not r.message:
        return {}
    try:
        m = json.loads(r.message)
        return m if isinstance(m, dict) else {}
    except ValueError:
        return {"message": r.message[:300]}            # runs recorded before the step record existed


def expected_session(s: Session, d: date) -> date:
    """The session the data should have: `d`, unless the CSE did not trade that day."""
    closed = [r for r in s.scalars(select(JobRun).where(JobRun.job == "eod", JobRun.run_date == d, JobRun.ok.is_(True)))
              if str(_message(r).get("message", "")).startswith("no session")]
    return prev_weekday(d) if closed else d


def _as_utc(t: datetime | None) -> str | None:
    return t.isoformat(timespec="seconds") + "Z" if t else None


def health(s: Session, now: datetime, session: date, running: bool = False, admin: bool = False) -> dict[str, Any]:
    """`session` = the last finished session (jobs.last_trading_day(now))."""
    want = expected_session(s, session)

    def day_source(key: str, label: str, latest: date | None, expect: date = want) -> dict[str, Any]:
        return {"key": key, "label": label, "as_of": latest.isoformat() if latest else None, "stale": latest is None or latest < expect,
                "kind": "session"}
    prices = s.scalar(select(func.max(PriceDaily.date)))
    sources = [
        day_source("prices", "Prices", prices),
        day_source("analysis", "Analysis", s.scalar(select(func.max(Analysis.date)))),
        day_source("market", "Market (ASPI)", s.scalar(select(func.max(MarketDaily.date)).where(MarketDaily.aspi.is_not(None)))),
    ]
    sec = s.scalar(select(func.max(SectorDaily.date)))
    if sec is not None:
        sources.append(day_source("sectors", "Sector indices", sec))
    run = s.scalar(select(func.max(ScreenerRun.date)))
    if run is not None:
        sources.append(day_source("screener", "Candidate ranking", run))
    from .macro import SERIES as WORLD_CODES
    world = s.scalar(select(func.max(MacroDaily.date)).where(MacroDaily.code.in_(list(WORLD_CODES))))
    if world is not None:
        sources.append({"key": "world", "label": "World markets", "as_of": world.isoformat(), "kind": "days",
                        "stale": (now.date() - world).days > WORLD_MAX_AGE_DAYS})
    from .quant.rates import STALE_DAYS, TBILL
    tbill = s.scalar(select(func.max(MacroDaily.date)).where(MacroDaily.code == TBILL))
    if tbill is not None:                                   # CBSL publishes month-end T-bill yields about a month late
        sources.append({"key": "rates", "label": "T-bill rate (CBSL)", "as_of": tbill.isoformat(), "kind": "days",
                        "stale": (now.date() - tbill).days > STALE_DAYS})
    from .earnings_data import TV_KEY
    from .db import Preference
    tv = s.get(Preference, TV_KEY)
    if tv is not None and tv.value:                         # quarterly EPS history for the whole market (refreshed at least daily)
        at = datetime.fromisoformat(tv.value)
        sources.append({"key": "earnings", "label": "Earnings history", "as_of": _as_utc(at), "kind": "time",
                        "stale": (datetime.utcnow() - at).total_seconds() / 3600 > 36})
    from .results_watch import in_window, last_poll
    lp = last_poll(s)
    if lp is not None:                                      # the results watcher polls every 5 minutes during its hours
        sources.append({"key": "results_watch", "label": "Results watcher", "as_of": _as_utc(lp), "kind": "time",
                        "stale": in_window(now.replace(tzinfo=None)) and (datetime.utcnow() - lp).total_seconds() > 30 * 60})
    from . import world_sources as ws
    from .world_earnings import refreshed_at
    wr = refreshed_at(s)
    if wr is not None:                                      # GLB results: the whole list every 12 h, due reports every 15 min
        sources.append({"key": "world_results", "label": "World results", "as_of": _as_utc(wr), "kind": "time",
                        "stale": (datetime.utcnow() - wr).total_seconds() / 3600 > 26})
    for key, label, on, need in (("sec", "SEC EDGAR", ws.sec_enabled(), "SEC_CONTACT"), ("finnhub", "Finnhub", ws.finnhub_enabled(), "FINNHUB_API_KEY")):
        st = ws.status(key, s)
        ok_at = datetime.fromisoformat(st["ok_at"]) if st.get("ok_at") else None
        err = bool(st.get("error_at") and (ok_at is None or st["error_at"] > st["ok_at"]))
        sources.append({"key": key, "label": label, "as_of": _as_utc(ok_at), "kind": "time", "stale": on and err,
                        "note": (f"off: set {need} in backend/.env" if not on else (f"last error: {st.get('error')}" if err else None)), "optional": True})
    from . import world_live, world_markets
    lv = world_live.status(s)
    if lv:
        ok_at = datetime.fromisoformat(lv["ok_at"]) if lv.get("ok_at") else None
        busy = any(world_markets.status(m)["status"] in world_live.ACTIVE for m in ("US", "KRX"))
        sources.append({"key": "world_live", "label": "World live quotes & news", "as_of": _as_utc(ok_at), "kind": "time", "optional": True,
                        "stale": busy and (ok_at is None or (datetime.utcnow() - ok_at).total_seconds() > 15 * 60),
                        "note": (f"last error: {lv.get('error')}" if lv.get("error") else None)})
    from . import lk_rates
    from .db import BondQuote
    st = lk_rates.source_status(s)
    if st.get("policy") or st.get("calendar"):                 # the policy rate: only changes at decisions, never stale; the calendar every 6 h
        at = datetime.fromisoformat(max(x for x in (st.get("policy"), st.get("calendar")) if x))
        sources.append({"key": "lk_policy", "label": "Policy rate & calendar", "as_of": _as_utc(at), "kind": "time",
                        "stale": (datetime.utcnow() - at).total_seconds() / 3600 > 30, "optional": True})
    if st.get("feed"):                                          # the rates news feed: every 5 min, 06:00-22:00 Colombo
        at = datetime.fromisoformat(st["feed"])
        err = lk_rates.errors(s).get("feed")
        busy = lk_rates._in_hours(lk_rates._colombo_now())
        sources.append({"key": "lk_watch", "label": "Rates watcher", "as_of": _as_utc(at), "kind": "time",
                        "stale": busy and (datetime.utcnow() - at).total_seconds() > 20 * 60,
                        "note": (f"failing since {err.get('since')} UTC: {err.get('error')}" if err else None)})
    bills = lk_rates.last(s, lk_rates.BILLS[3])
    if bills:
        sources.append({"key": "lk_bills", "label": "T-bill yields", "as_of": bills[0].isoformat(), "kind": "days",
                        "stale": (now.date() - bills[0]).days > 9, "optional": True})
    bond = s.scalar(select(func.max(BondQuote.date)))
    if bond:
        wd = sum(1 for k in range(1, (now.date() - bond).days + 1) if (bond + timedelta(days=k)).weekday() < 5)
        sources.append({"key": "lk_bonds", "label": "Bond yields", "as_of": bond.isoformat(), "kind": "days", "stale": wd > 3, "optional": True})
    from . import lk_curve
    cv = lk_curve.status(s)
    if cv:
        wd = sum(1 for k in range(1, (now.date() - cv["date"]).days + 1) if (cv["date"] + timedelta(days=k)).weekday() < 5)
        sources.append({"key": "lk_curve", "label": "Bond curve (ICE prices)", "as_of": cv["date"].isoformat(), "kind": "days", "stale": wd > 3,
                        "optional": True, "note": f"{cv['bonds']} bonds, {cv['stale']} with old prices left out" if cv["stale"] else f"{cv['bonds']} bonds"})
    fetched = s.scalar(select(func.max(Headline.fetched_at)))                  # UTC
    if fetched is not None:
        age = (datetime.utcnow() - fetched).total_seconds() / 3600
        sources.append({"key": "headlines", "label": "News", "as_of": _as_utc(fetched), "kind": "time", "stale": age > HEADLINES_MAX_AGE_HOURS})

    runs = s.scalars(select(JobRun).where(JobRun.job == "eod", JobRun.run_date >= want).order_by(JobRun.started_at.desc())).all()
    last_ok = next((r for r in runs if r.ok), None)
    latest = runs[0] if runs else None
    shown = last_ok or latest
    msg = _message(shown)
    steps = msg.get("steps") or {}
    failing = [k for k, v in steps.items() if not v.get("ok", True)]
    info = {
        "run_date": shown.run_date.isoformat() if shown else None, "ok": bool(shown and shown.ok), "at": _as_utc(shown.started_at) if shown else None,
        "late": bool(msg.get("late")), "attempts": len(runs), "failed_steps": failing, "analysed": msg.get("analysed"),
    }
    if admin:                                                                   # the details can name other people's stocks
        info.update({"steps": steps, "errors": msg.get("errors"), "late_note": msg.get("late"), "message": msg.get("message")})

    stale = [x["label"] for x in sources if x["stale"] and x["key"] in ("prices", "analysis", "market")]
    if stale and not last_ok:
        status = "failed" if runs and not runs[0].ok else "stale"
    elif stale:
        status = "stale"
    elif failing:
        status = "partial"
    else:
        status = "ok"
    from .quant import checks
    try:
        spikes = checks.price_spikes(s, [x for (x,) in s.execute(select(PriceDaily.symbol).distinct())])
    except Exception as exc:  # noqa: BLE001 - an extra check must never take the strip down
        logging.getLogger(__name__).warning("spike check: %s", exc)
        spikes = []
    return {"status": status, "session": session.isoformat(), "expected": want.isoformat(), "running": running, "sources": sources,
            "run": info, "stale": stale, "spikes": {"count": len(spikes), "items": spikes[:10] if admin else []}}
