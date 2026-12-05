"""Phone notifications (Web Push to the iPhone home-screen app or any browser that allowed them), replacing Telegram.

Every message to the owner already goes through telegram_bot.send_text; it now asks route() first. route() pushes it
to the owner's devices and says whether Telegram should still get it:
- mode "telegram": no device has subscribed yet: Telegram only (as before);
- mode "both": a device subscribed: push and Telegram, until push has worked for 7 days in a row (a failed push
  restarts the count), then the mode becomes "push" by itself;
- mode "push": push only; Telegram is the fallback for a message no device could take (none subscribed, or every
  push failed). The SET page can force "both" or "telegram" at any time.
Signing keys (VAPID) are made once and kept in the data folder. A subscription the push service says is gone (404/410)
is deleted. iPhones need iOS 16.4+ and the app added to the home screen (not a Safari tab).
"""
from __future__ import annotations

import base64
import html
import json
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select

from .config import DATA_DIR, settings
from .db import Preference, PushSub, SessionLocal

log = logging.getLogger(__name__)
KEY_FILE = DATA_DIR / "vapid_private.pem"
STATE_KEY = "notify_state"
TRIAL_DAYS = 7


def cfg() -> dict[str, Any]:
    return {"enabled": True, "trial_days": TRIAL_DAYS, **(settings().get("push") or {})}


# ---------------------------------------------------------------- keys
def _vapid(path: Path | None = None) -> Any:
    from py_vapid import Vapid02
    path = path or KEY_FILE
    if not path.exists():
        v = Vapid02()
        v.generate_keys()
        path.parent.mkdir(parents=True, exist_ok=True)
        v.save_key(str(path))
        log.info("push: made new signing keys in %s", path)
    return Vapid02.from_file(str(path))


def public_key(path: Path | None = None) -> str:
    """The applicationServerKey the browser needs: the public key as an uncompressed point, base64url without padding."""
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    raw = _vapid(path).public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


# ---------------------------------------------------------------- the message
def plain(text: str) -> tuple[str, str]:
    """A Telegram HTML message -> (title, body) for a notification: the first line (its bold part if any) is the title."""
    lines = [ln for ln in (text or "").strip().split("\n") if ln.strip()]
    if not lines:
        return "CSE Advisor", ""
    first = lines[0]
    bold = re.search(r"<b>(.*?)</b>", first)
    strip = lambda s: html.unescape(re.sub(r"<[^>]+>", "", s)).strip()        # noqa: E731
    if bold and len(lines) > 1:
        title, rest = strip(first), lines[1:]
    elif bold:
        title, rest = strip(bold.group(0)), [first.replace(bold.group(0), "", 1)]
    else:
        title, rest = "CSE Advisor", lines
    body = "\n".join(x for x in (strip(r) for r in rest) if x)
    return title[:80] or "CSE Advisor", body[:900]


# ---------------------------------------------------------------- state
def state(s: Any) -> dict[str, Any]:
    p = s.get(Preference, STATE_KEY)
    return dict(p.value) if p and isinstance(p.value, dict) else {"mode": "telegram"}


def set_mode(mode: str) -> dict[str, Any]:
    if mode not in ("telegram", "both", "push", "auto"):
        raise ValueError("mode must be telegram, both, push or auto")
    with SessionLocal.begin() as s:
        st = state(s)
        if mode == "auto":                       # back to the automatic switch: both now, push after the trial
            st.update(mode="both", forced=False, trial_from=datetime.utcnow().isoformat(timespec="seconds"))
        else:
            st.update(mode=mode, forced=True)
        s.merge(Preference(key=STATE_KEY, value=st))
        return st


def owner_subs(s: Any) -> list[PushSub]:
    from . import accounts
    return list(s.scalars(select(PushSub).where(PushSub.user_id == accounts.telegram_owner(s))))


# ---------------------------------------------------------------- sending
def _send_one(sub: PushSub, payload: dict[str, Any], vapid: Any) -> str:
    """'ok' | 'gone' (the subscription no longer exists) | 'fail'. An urgent payload asks the push service to deliver
    at once (Urgency: high) even to a phone saving battery."""
    from pywebpush import WebPushException, webpush
    try:
        webpush({"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}}, data=json.dumps(payload),
                vapid_private_key=vapid, vapid_claims={"sub": sub.origin or "https://localhost"}, ttl=12 * 3600, timeout=15,
                headers={"Urgency": "high"} if payload.get("urgent") else None)
        return "ok"
    except WebPushException as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None)
        log.warning("push to %s failed: %s", (sub.device or "")[:40], str(exc)[:160])
        return "gone" if code in (404, 410) else "fail"
    except Exception as exc:  # noqa: BLE001 - network
        log.warning("push failed: %s", str(exc)[:160])
        return "fail"


def push(subs: list[PushSub], title: str, body: str, url: str = "/", tag: str | None = None, send: Any = None,
         urgent: bool = False) -> dict[str, int]:
    """Push to these devices (network first), then record the outcome in one short write. `urgent`: the phone keeps it
    on screen until dismissed and vibrates (frontend/public/sw.js)."""
    if not subs:
        return {"ok": 0, "fail": 0, "gone": 0}
    vapid = _vapid() if send is None else None
    send = send or (lambda sub, payload: _send_one(sub, payload, vapid))
    payload = {"title": title, "body": body, "url": url, "tag": tag or f"cse-{datetime.utcnow():%H%M%S%f}"}
    if urgent:
        payload["urgent"] = True
    results = {sub.id: send(sub, payload) for sub in subs}
    with SessionLocal.begin() as s:
        for sid, res in results.items():
            row = s.get(PushSub, sid)
            if row is None:
                continue
            if res == "ok":
                row.last_ok, row.fails = datetime.utcnow(), 0
            elif res == "gone":
                s.delete(row)
            else:
                row.fails = (row.fails or 0) + 1
    out = {"ok": 0, "fail": 0, "gone": 0}
    for r in results.values():
        out[r] += 1
    return out


def route(text: str, url: str = "/", send: Any = None, now: datetime | None = None, urgent: bool = False) -> bool:
    """Push a message for the owner to their devices. Returns True when Telegram should send it too."""
    if not cfg()["enabled"]:
        return True
    now = now or datetime.utcnow()
    with SessionLocal() as s:
        subs = owner_subs(s)
        st = state(s)
    if not subs or (st.get("forced") and st.get("mode") == "telegram"):
        return True                                              # nothing to push to, or Telegram only by choice
    title, body = plain(text)
    res = push(subs, title, body, url, send=send, urgent=urgent)
    delivered = res["ok"] > 0
    with SessionLocal.begin() as s:
        st = state(s)
        if not st.get("forced"):
            if st.get("mode") == "telegram":                     # the first subscription starts the trial
                st.update(mode="both", trial_from=now.isoformat(timespec="seconds"))
            if not delivered or res["fail"]:
                st["trial_from"] = now.isoformat(timespec="seconds")   # a failure restarts the count
                st["last_fail"] = now.isoformat(timespec="seconds")
            elif st.get("mode") == "both" and st.get("trial_from") and \
                    now - datetime.fromisoformat(st["trial_from"]) >= timedelta(days=int(cfg()["trial_days"])):
                st["mode"] = "push"                              # a clean week: Telegram steps back to fallback only
                st["switched"] = now.isoformat(timespec="seconds")
        st["last_push"] = now.isoformat(timespec="seconds")
        s.merge(Preference(key=STATE_KEY, value=st))
        mode = st.get("mode", "both")
    if mode == "telegram":
        return True
    if mode == "both":
        return True
    return not delivered                                         # "push": Telegram only when no device took it


_dev_cache: dict[str, Any] = {"at": datetime.min, "n": 0}


def has_devices() -> bool:
    """Has the owner any device to push to? (cached a minute: telegram_bot.enabled() asks often)"""
    if datetime.utcnow() - _dev_cache["at"] > timedelta(seconds=60):
        try:
            with SessionLocal() as s:
                _dev_cache["n"] = len(owner_subs(s))
        except Exception:  # noqa: BLE001
            _dev_cache["n"] = 0
        _dev_cache["at"] = datetime.utcnow()
    return bool(_dev_cache["n"]) and bool(cfg()["enabled"])
