"""Notifications to the owner's phone or browser (Web Push), without a third-party account.

The server's signing key pair (VAPID) is made once and kept in the database; browsers that the owner
allows send their subscription here. A subscription the push service reports as gone is dropped.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import time

from .db import DB

log = logging.getLogger("arah.push")
def _contact() -> str:
    """The VAPID "sub" claim. Apple's push service rejects one that is not a real https: or mailto: address, so the
    app's own public address is used when set; otherwise a reserved example address (no personal data either way)."""
    import os

    url = os.environ.get("ARAH_PUBLIC_URL", "").strip().rstrip("/")
    return url if url.startswith("https://") else "mailto:push@example.com"


_VAPID: dict = {}


def _vapid(db: DB):
    """The signing key as py_vapid reads it. pywebpush cannot parse a PEM string itself ("Could not deserialize key
    data"), which made every push fail before it was sent."""
    from py_vapid import Vapid

    pem = _keys(db)["private_pem"]
    if _VAPID.get("pem") != pem:
        _VAPID.update(pem=pem, v=Vapid.from_pem(pem.encode()))
    return _VAPID["v"]


def _keys(db: DB) -> dict:
    keys = db.get("vapid")
    if keys:
        return keys
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    priv = ec.generate_private_key(ec.SECP256R1())
    pem = priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()
    raw = priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    keys = {"private_pem": pem, "public": base64.urlsafe_b64encode(raw).decode().rstrip("=")}
    db.set("vapid", keys)
    return keys


def public_key(db: DB) -> str:
    return _keys(db)["public"]


def subscriptions(db: DB) -> list[dict]:
    return db.get("push_subs") or []


def subscribe(db: DB, sub: dict) -> int:
    if not isinstance(sub, dict) or not str(sub.get("endpoint", "")).startswith("https://"):
        raise ValueError("not a push subscription")
    keys = sub.get("keys") or {}
    if not keys.get("p256dh") or not keys.get("auth"):
        raise ValueError("subscription has no keys")
    subs = [s for s in subscriptions(db) if s["endpoint"] != sub["endpoint"]]
    subs.append({"endpoint": sub["endpoint"], "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]}, "at": int(time.time())})
    db.set("push_subs", subs[-10:])  # one owner, a few devices
    return len(subs[-10:])


def unsubscribe(db: DB, endpoint: str) -> None:
    db.set("push_subs", [s for s in subscriptions(db) if s["endpoint"] != endpoint])


def _send_one(db: DB, sub: dict, payload: str) -> dict:
    """One device. Never raises: the result says whether the push service took it and, if not, why."""
    from pywebpush import WebPushException, webpush

    host = sub["endpoint"].split("/")[2] if "//" in sub["endpoint"] else "?"
    try:
        webpush(subscription_info={"endpoint": sub["endpoint"], "keys": sub["keys"]}, data=payload,
                vapid_private_key=_vapid(db), vapid_claims={"sub": _contact()}, ttl=6 * 3600, timeout=15)
        return {"ok": True, "host": host}
    except WebPushException as e:
        status = getattr(e.response, "status_code", None)
        if status in (404, 410):
            unsubscribe(db, sub["endpoint"])
        text = (e.response.text if e.response is not None else str(e))[:160]
        log.warning("push to %s failed (%s): %s", host, status, text)
        return {"ok": False, "host": host, "status": status, "error": text}
    except Exception as e:  # a bad key, a network error: reported, not raised
        log.warning("push to %s failed: %s", host, e)
        return {"ok": False, "host": host, "status": None, "error": f"{type(e).__name__}: {str(e)[:140]}"}


async def notify(db: DB, title: str, body: str, url: str = "/", tag: str | None = None, kind: str | None = None,
                 urgent: bool = False) -> int:
    """Send to every subscribed device. Returns how many accepted it. With a `kind`, the owner's switches in Atur
    and the quiet hours decide whether it goes out at all; without one (tests, welcome) it always goes. `urgent` lets
    it through the quiet hours, never past a switched-off kind."""
    from .notif import allowed

    if kind and not allowed(db, kind, urgent=urgent):
        log.info("push %s held back by settings or quiet hours", kind)
        return 0
    subs = subscriptions(db)
    if not subs:
        return 0
    payload = json.dumps({"title": title[:80], "body": body[:240], "url": url, "tag": tag or url})
    results = await asyncio.gather(*(asyncio.to_thread(_send_one, db, s, payload) for s in subs))
    sent = sum(1 for r in results if r["ok"])
    log.info("push sent to %d of %d devices", sent, len(subs))
    db.set("push_last", {"at": int(time.time()), "title": title[:80], "sent": sent, "devices": len(subs),
                         "errors": [r for r in results if not r["ok"]][:3]})
    return sent
