"""A Telegram call whose connection is cut before it is made is tried again; any other error is raised at once."""
import httpx
import pytest

from cse_advisor import telegram_bot


class Resp:
    def raise_for_status(self):
        pass

    def json(self):
        return {"ok": True}


def test_dropped_connection_is_retried_then_succeeds(monkeypatch):
    calls = []

    def post(url, **kw):
        calls.append(url)
        if len(calls) < 3:
            raise httpx.ConnectError("connection forcibly closed")
        return Resp()

    monkeypatch.setattr(telegram_bot.httpx, "post", post)
    monkeypatch.setattr(telegram_bot.time, "sleep", lambda s: None)
    monkeypatch.setattr(telegram_bot, "_token", lambda: "t")
    assert telegram_bot._api("sendMessage", {"chat_id": "1"}) == {"ok": True}
    assert len(calls) == 3


def test_gives_up_after_the_last_try_and_does_not_retry_other_errors(monkeypatch):
    n = {"c": 0, "o": 0}

    def down(url, **kw):
        n["c"] += 1
        raise httpx.ConnectError("down")

    def bad(url, **kw):
        n["o"] += 1
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(telegram_bot.time, "sleep", lambda s: None)
    monkeypatch.setattr(telegram_bot, "_token", lambda: "t")
    monkeypatch.setattr(telegram_bot.httpx, "post", down)
    with pytest.raises(httpx.ConnectError):
        telegram_bot._api("sendMessage", {}, tries=3)
    assert n["c"] == 3
    monkeypatch.setattr(telegram_bot.httpx, "post", bad)
    with pytest.raises(httpx.ReadTimeout):
        telegram_bot._api("sendMessage", {})
    assert n["o"] == 1                                   # a timeout may have been delivered: never retried
