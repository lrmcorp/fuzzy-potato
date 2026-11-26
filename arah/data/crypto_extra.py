"""More crypto data from public, keyless sources; ideas from trawangan (Apache-2.0, see docs/THIRD_PARTY.md).

- Indodax (Indonesian exchange): BTC, ETH and USDT priced in rupiah, with daily candles for the change and a sparkline.
- Hyperliquid: funding and open interest for BTC and ETH (a funding source that geo-blocks less than Binance).
- Crypto market indices from CoinGecko's /global: TOTAL (all crypto), TOTAL2 (without BTC), TOTAL3 (without BTC
  and ETH), OTHERS (outside the top 10) and BTC.D, kept as a daily history so their trend can be read later.

Every fetch may fail; what is stored stays until a newer value arrives, and the page says how old it is.
"""
from __future__ import annotations

import logging
import time

import httpx

from ..db import DB

log = logging.getLogger("arah.crypto_extra")

INDODAX_PAIRS = {"BTC": "btcidr", "ETH": "ethidr", "USDT": "usdtidr"}
HL_COINS = ("BTC", "ETH")
UA = {"User-Agent": "Mozilla/5.0"}


# ---------- parsers (pure, tested with the live payload shapes)

def parse_indodax_ticker(d: dict) -> dict:
    t = d["ticker"]
    return {"last": float(t["last"]), "high": float(t["high"]), "low": float(t["low"]), "vol_idr": float(t.get("vol_idr") or 0),
            "at": int(t.get("server_time") or time.time())}


def parse_indodax_history(rows: list) -> list[dict]:
    return [{"t": int(r["Time"]), "c": float(r["Close"])} for r in rows if r.get("Close")]


def parse_hyperliquid(d: list) -> dict:
    """metaAndAssetCtxs: [meta with universe names, contexts in the same order]."""
    names = [u["name"] for u in d[0]["universe"]]
    out = {}
    for c in HL_COINS:
        if c in names:
            ctx = d[1][names.index(c)]
            px = float(ctx["markPx"])
            out[c] = {"funding": float(ctx["funding"]), "oi_coins": float(ctx["openInterest"]), "oi_usd": float(ctx["openInterest"]) * px,
                      "price": px}
    return out


def macro_from_global(d: dict) -> dict:
    """TOTAL, TOTAL2, TOTAL3, OTHERS and BTC.D from CoinGecko's /global (market caps in USD, shares in percent)."""
    g = d["data"]
    total = float(g["total_market_cap"]["usd"])
    pct = {k: float(v) for k, v in g["market_cap_percentage"].items()}
    btc, eth = pct.get("btc", 0.0), pct.get("eth", 0.0)
    top10 = sum(sorted(pct.values(), reverse=True)[:10])
    return {"TOTAL": total, "TOTAL2": total * (1 - btc / 100), "TOTAL3": total * (1 - (btc + eth) / 100),
            "OTHERS": total * max(0.0, 1 - top10 / 100), "BTC.D": btc, "ETH.D": eth}


def _append_daily(db: DB, key: str, value: dict, keep: int = 400) -> None:
    day = time.strftime("%Y-%m-%d")
    hist = [x for x in (db.get(key) or []) if x.get("day") != day] + [{"day": day, "at": int(time.time()), **value}]
    db.set(key, hist[-keep:])


# ---------- fetch

async def refresh(db: DB, force: bool = False) -> dict:
    """At most every 15 minutes; returns what each source answered."""
    if not force and time.time() - (db.get("crypto_extra_at") or 0) < 900:
        return db.get("crypto_extra_report") or {}
    db.set("crypto_extra_at", int(time.time()))
    rep: dict = {"at": int(time.time())}
    async with httpx.AsyncClient(timeout=15, headers=UA) as client:
        try:
            out = {}
            now = int(time.time())
            for coin, pair in INDODAX_PAIRS.items():
                t = parse_indodax_ticker((await client.get(f"https://indodax.com/api/ticker/{pair}")).json())
                hist = parse_indodax_history((await client.get(
                    "https://indodax.com/tradingview/history_v2",
                    params={"symbol": pair.upper(), "tf": "1D", "from": now - 95 * 86400, "to": now})).json())
                # The last candle is today's, still moving; yesterday's close is the one before it.
                prev = hist[-2]["c"] if len(hist) >= 2 else None
                out[coin] = {**t, "prev": prev, "chg1d": (t["last"] / prev - 1) * 100 if prev else None,
                             "spark": [h["c"] for h in hist[-60:]]}
            db.set("indodax", {"at": int(time.time()), "items": out})
            rep["indodax"] = {"ok": True}
        except Exception as e:
            rep["indodax"] = {"ok": False, "error": str(e)[:80]}
            log.info("indodax unavailable: %s", e)
        try:
            r = await client.post("https://api.hyperliquid.xyz/info", json={"type": "metaAndAssetCtxs"})
            hl = parse_hyperliquid(r.json())
            db.set("hyperliquid", {"at": int(time.time()), "items": hl})
            _append_daily(db, "crypto_oi_hist", {c: v["oi_usd"] for c, v in hl.items()} | {"BTC_px": hl.get("BTC", {}).get("price")})
            rep["hyperliquid"] = {"ok": True}
        except Exception as e:
            rep["hyperliquid"] = {"ok": False, "error": str(e)[:80]}
            log.info("hyperliquid unavailable: %s", e)
        try:
            r = await client.get("https://api.coingecko.com/api/v3/global")
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            m = macro_from_global(r.json())
            db.set("crypto_macro", {"at": int(time.time()), **m})
            _append_daily(db, "crypto_macro_hist", m)
            rep["macro"] = {"ok": True}
        except Exception as e:
            rep["macro"] = {"ok": False, "error": str(e)[:80]}
            log.info("crypto macro unavailable: %s", e)
    db.set("crypto_extra_report", rep)
    return rep


# ---------- readings used by the regime score

def oi_score(hist: list[dict], days: int = 7) -> tuple[float | None, dict | None]:
    """Open interest against price over a week (BTC): rising OI with rising price is a healthy trend; rising OI into a
    falling price means new shorts or trapped longs; falling OI is leverage leaving."""
    rows = [h for h in hist if h.get("BTC") and h.get("BTC_px")]
    if len(rows) < days + 1:
        return None, None
    a, b = rows[-1 - days], rows[-1]
    oi = (b["BTC"] / a["BTC"] - 1) * 100
    px = (b["BTC_px"] / a["BTC_px"] - 1) * 100
    if px >= 0:
        s = 70.0 if oi >= 0 else 55.0
    else:
        s = 25.0 if oi >= 0 else 45.0
    return s, {"oi_chg": oi, "px_chg": px, "days": days}


def alt_from_total3(hist: list[dict], days: int = 20) -> tuple[float | None, dict | None]:
    """TOTAL3's share of TOTAL rising over ~a month means money is spreading beyond BTC and ETH (alt participation)."""
    rows = [h for h in hist if h.get("TOTAL") and h.get("TOTAL3")]
    if len(rows) < days + 1:
        return None, None
    a, b = rows[-1 - days], rows[-1]
    ra, rb = a["TOTAL3"] / a["TOTAL"], b["TOTAL3"] / b["TOTAL"]
    return (75.0 if rb > ra else 35.0), {"share_now": rb * 100, "share_then": ra * 100, "days": days}
