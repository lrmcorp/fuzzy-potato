"""Broker prices pushed from MetaTrader 5 by the ArahMT5Bridge Expert Advisor (web/public/mt5/ArahMT5Bridge.mq5).

MT5 runs on the owner's own Windows computer or VPS; the EA posts quotes over HTTPS with a shared token
(ARAH_MT5_TOKEN). Nothing here can place an order: ARAH only reads. Pattern after trawangan (Apache-2.0).
"""
from __future__ import annotations

import hmac
import math
import os
import re
import time

from .db import DB

SYMBOL = re.compile(r"^[A-Za-z0-9._#-]{1,24}$")
MAX_SYMBOLS = 40


def token() -> str:
    t = os.environ.get("ARAH_MT5_TOKEN", "").strip()
    return t if len(t) >= 24 else ""


def authorised(given: str | None) -> bool:
    t = token()
    return bool(t) and hmac.compare_digest(t, (given or "").strip())


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and x > 0 else None


def accept(db: DB, body: dict) -> int:
    """Store the quotes of one push; returns how many were valid. Bad rows are skipped, never raised."""
    if not isinstance(body, dict):
        raise ValueError("not a JSON object")
    rows = body.get("quotes")
    if not isinstance(rows, list):
        raise ValueError("quotes must be a list")
    now = int(time.time())
    store = (db.get("mt5_quotes") or {}).get("items") or {}
    n = 0
    for q in rows[:MAX_SYMBOLS]:
        if not isinstance(q, dict) or not SYMBOL.match(str(q.get("symbol", ""))):
            continue
        bid, ask = _num(q.get("bid")), _num(q.get("ask"))
        if not bid or not ask or ask < bid:
            continue
        mid = (bid + ask) / 2
        prev = _num(q.get("prev"))
        t = q.get("time")
        store[q["symbol"]] = {"bid": bid, "ask": ask, "mid": mid, "spread": ask - bid, "prev": prev,
                              "chg1d": (mid / prev - 1) * 100 if prev else None,
                              "time": int(t) if isinstance(t, (int, float)) and 0 < t < 4e9 else now, "at": now}
        n += 1
    # A symbol the EA stopped sending for a day is dropped, so the list does not keep stale prices.
    store = {k: v for k, v in store.items() if now - v["at"] < 86400}
    server = re.sub(r"[^A-Za-z0-9 ._-]", "", str(body.get("server", "")))[:60]
    db.set("mt5_quotes", {"at": now, "server": server, "items": store})
    return n


def view(db: DB) -> dict:
    d = db.get("mt5_quotes") or {}
    return {"configured": bool(token()), "at": d.get("at"), "server": d.get("server"),
            "items": [{"symbol": k, **v} for k, v in sorted((d.get("items") or {}).items())]}
