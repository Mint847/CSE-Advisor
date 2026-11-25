"""Routes for phone notifications (Web Push), the morning brief (BRIEF), Ask AI (ASK) and the AI spending status."""
from __future__ import annotations

import threading
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from . import brief, llm, notify
from .auth import User, current_user, require_admin
from .db import LlmUsage, PushSub, SessionLocal

router = APIRouter()


def _jsonable(o: Any) -> Any:
    from .engine import _jsonable as j
    return j(o)


# ---------------------------------------------------------------- push
@router.get("/api/push/key")
def push_key(_: User = Depends(current_user)) -> dict[str, Any]:
    try:
        return {"key": notify.public_key(), "enabled": bool(notify.cfg()["enabled"])}
    except Exception as exc:  # noqa: BLE001 - the push library missing on this install
        raise HTTPException(503, f"Push isn't available on this server: {str(exc)[:120]}") from None


class SubKeys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class SubIn(BaseModel):
    endpoint: str = Field(max_length=600)
    keys: SubKeys


@router.post("/api/push/subscribe")
def push_subscribe(body: SubIn, request: Request, u: User = Depends(current_user)) -> dict[str, Any]:
    if not body.endpoint.startswith("https://"):
        raise HTTPException(400, "Not a push endpoint")
    origin = request.headers.get("origin") or str(request.base_url).rstrip("/")
    with SessionLocal.begin() as s:
        row = s.scalar(select(PushSub).where(PushSub.endpoint == body.endpoint))
        if row is None:
            row = PushSub(endpoint=body.endpoint, user_id=u.uid, p256dh=body.keys.p256dh, auth=body.keys.auth)
            s.add(row)
        row.user_id, row.p256dh, row.auth, row.fails = u.uid, body.keys.p256dh, body.keys.auth, 0
        row.origin = origin[:200] if origin.startswith("https://") else None
        row.device = (request.headers.get("user-agent") or "")[:200]
    notify._dev_cache["at"] = datetime.min
    return {"ok": True}


class EndpointIn(BaseModel):
    endpoint: str = Field(max_length=600)


@router.post("/api/push/unsubscribe")
def push_unsubscribe(body: EndpointIn, u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        row = s.scalar(select(PushSub).where(PushSub.endpoint == body.endpoint, PushSub.user_id == u.uid))
        if row is not None:
            s.delete(row)
    notify._dev_cache["at"] = datetime.min
    return {"ok": True}


@router.post("/api/push/test")
def push_test(u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        subs = list(s.scalars(select(PushSub).where(PushSub.user_id == u.uid)))
    if not subs:
        raise HTTPException(400, "No device has turned notifications on yet.")
    res = notify.push(subs, "CSE Advisor test", f"Notifications work on this device ({datetime.now():%H:%M}).", "/settings")
    return {"devices": len(subs), **res}


@router.get("/api/notify")
def notify_status(u: User = Depends(current_user)) -> dict[str, Any]:
    from . import telegram_bot
    with SessionLocal() as s:
        st = notify.state(s)
        mine = [{"id": p.id, "device": p.device, "created": p.created, "last_ok": p.last_ok, "fails": p.fails}
                for p in s.scalars(select(PushSub).where(PushSub.user_id == u.uid))]
    return _jsonable({"state": st, "devices": mine, "telegram": bool(telegram_bot._token() and telegram_bot._chat()),
                      "trial_days": notify.cfg()["trial_days"]})


class ModeIn(BaseModel):
    mode: Literal["telegram", "both", "push", "auto"]


@router.post("/api/notify/mode")
def notify_mode(body: ModeIn, _: User = Depends(require_admin)) -> dict[str, Any]:
    return _jsonable({"state": notify.set_mode(body.mode)})


# ---------------------------------------------------------------- brief
@router.get("/api/brief")
def brief_view(day: date | None = None, _: User = Depends(current_user)) -> dict[str, Any]:
    return _jsonable({"brief": brief.saved(day), "llm": llm.status()})


@router.post("/api/brief/run")
def brief_run(send: bool = False, _: User = Depends(require_admin)) -> dict[str, Any]:
    return _jsonable(brief.run(send=send))


# ---------------------------------------------------------------- ask
class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=6000)


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    history: list[Turn] = Field(default_factory=list, max_length=12)


_ask_lock = threading.Semaphore(2)                    # at most two questions at once on the Pi


@router.post("/api/ask")
def ask_view(body: AskIn, u: User = Depends(current_user)) -> dict[str, Any]:
    from . import ask
    if not _ask_lock.acquire(timeout=60):
        raise HTTPException(429, "Busy with other questions; try again in a minute.")
    try:
        return _jsonable(ask.answer(body.question, u.uid, [t.model_dump() for t in body.history]))
    except (llm.Off, llm.CapReached) as exc:
        raise HTTPException(400, str(exc)) from None
    except Exception as exc:  # noqa: BLE001
        import anthropic
        if isinstance(exc, anthropic.RateLimitError):
            raise HTTPException(429, "Claude is rate-limiting this key; try again shortly.") from None
        if isinstance(exc, anthropic.AuthenticationError):
            raise HTTPException(400, "The Claude API key was refused: check ANTHROPIC_API_KEY in backend/.env.") from None
        if isinstance(exc, (anthropic.APIStatusError, anthropic.APIConnectionError)):
            raise HTTPException(502, f"Claude couldn't be reached: {str(exc)[:160]}") from None
        raise
    finally:
        _ask_lock.release()


@router.get("/api/llm")
def llm_view(_: User = Depends(current_user)) -> dict[str, Any]:
    now = datetime.utcnow()
    with SessionLocal() as s:
        by = s.execute(select(LlmUsage.purpose, func.count(), func.sum(LlmUsage.cost_usd)).where(LlmUsage.at >= datetime(now.year, now.month, 1))
                       .group_by(LlmUsage.purpose)).all()
    return {**llm.status(), "by_purpose": [{"purpose": p, "calls": n, "usd": round(float(c or 0), 4)} for p, n, c in by]}
