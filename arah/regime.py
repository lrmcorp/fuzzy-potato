"""Kondisi pasar: distribution days, follow-through day, breadth and how much of the capital may sit in stocks;
plus the crypto regime.

Methods adapted from tradermonty/claude-trading-skills (MIT licence): ibd-distribution-day-monitor,
ftd-detector, market-breadth-analyzer, exposure-coach and crypto-regime-analyzer. The rules are theirs (after
William O'Neil for distribution and follow-through days); the data is ARAH's own daily bars, so no paid feed is
needed. Each function takes plain arrays so it can be tested without a database.
"""
from __future__ import annotations

import logging
import time

import httpx
import numpy as np

from .db import DB
from .signals import fmt_num
from .universe import BY_KEY, STOCKS

log = logging.getLogger("arah.regime")

DD_DROP = 0.002       # a distribution day closes at least 0.2% lower...
DD_LIFE = 25          # ...stays active for 25 sessions...
DD_INVALID = 0.05     # ...unless the index has since risen 5% above that close
FTD_GAIN = 0.0125     # a follow-through day gains at least 1.25% on higher volume...
FTD_WINDOW = (4, 10)  # ...on day 4 to 10 of a rally attempt
CORRECTION = 0.08     # an index 8% or more below its 3-month high is in a correction

RISK = {
    "normal": ("Normal", 100, "Masuk normal"),
    "waspada": ("Waspada", 75, "Hindari menambah posisi baru"),
    "tinggi": ("Tinggi", 50, "Kurangi porsi saham"),
    "parah": ("Parah", 25, "Utamakan kas"),
}


# ---------- distribution days

def distribution_days(c: np.ndarray, v: np.ndarray, h: np.ndarray | None = None) -> list[dict]:
    """Active distribution days, newest last: {i, age, close}. A day counts when it closes at least 0.2% lower on
    higher volume than the day before; it stays active for 25 sessions unless the index later rose 5% above it."""
    n = len(c)
    hi = h if h is not None else c
    out = []
    for i in range(max(1, n - DD_LIFE - 1), n):
        if not (v[i] > 0 and v[i - 1] > 0):
            continue
        if c[i] <= c[i - 1] * (1 - DD_DROP) and v[i] > v[i - 1]:
            age = n - 1 - i
            if age > DD_LIFE:
                continue
            later_high = float(np.max(hi[i + 1:])) if i + 1 < n else 0.0
            if later_high >= c[i] * (1 + DD_INVALID):
                continue
            out.append({"i": i, "age": age, "close": float(c[i])})
    return out


def dd_risk(days: list[dict], below_ma: bool) -> str:
    d5 = sum(1 for d in days if d["age"] <= 5)
    d15 = sum(1 for d in days if d["age"] <= 15)
    d25 = len(days)
    if d25 >= 6 or d15 >= 4 or (below_ma and d25 >= 5):
        return "parah"
    if d25 >= 5 or d15 >= 3 or d5 >= 2:
        return "tinggi"
    if d25 >= 3:
        return "waspada"
    return "normal"


# ---------- follow-through day

def follow_through(c: np.ndarray, h: np.ndarray, l: np.ndarray, v: np.ndarray, lookback: int = 63) -> dict:
    """Where the index stands after a correction.

    tren         not in a correction (less than 8% below its 3-month high)
    koreksi      in a correction, no rally attempt yet (or the last one failed)
    percobaan    rally attempt, day 1 to 3 from the low
    jendela      day 4 to 10, waiting for a follow-through day
    terkonfirmasi a follow-through day happened and the day-1 low still holds
    """
    n = len(c)
    if n < 30:
        return {"state": None}
    start = max(0, n - lookback)
    peak = float(np.max(c[start:]))
    if c[-1] >= peak * (1 - CORRECTION) and float(np.min(l[start:])) >= peak * (1 - CORRECTION):
        return {"state": "tren", "from_high": float(c[-1] / peak - 1) * 100}
    # The correction's low: the lowest low since the 3-month peak.
    p = start + int(np.argmax(c[start:]))
    low_i = p + int(np.argmin(l[p:]))
    # Day 1: the first day after the low that closes up (or the low day itself when it closed up).
    d1 = next((i for i in range(low_i, n) if i > 0 and c[i] > c[i - 1]), None)
    if d1 is None:
        return {"state": "koreksi", "from_high": float(c[-1] / peak - 1) * 100, "low": float(l[low_i])}
    day1_low = float(l[low_i])
    if float(np.min(l[d1:])) < day1_low:  # undercut: the attempt failed
        return {"state": "koreksi", "from_high": float(c[-1] / peak - 1) * 100, "low": float(np.min(l[d1:]))}
    day = n - d1  # day 1 is d1
    ftd = None
    for i in range(d1 + FTD_WINDOW[0] - 1, min(n, d1 + FTD_WINDOW[1])):
        if c[i] >= c[i - 1] * (1 + FTD_GAIN) and v[i] > v[i - 1] > 0:
            ftd = i
            break
    base = {"from_high": float(c[-1] / peak - 1) * 100, "low": day1_low, "day": day}
    if ftd is not None:
        warn = bool(c[-1] < l[ftd])
        return {**base, "state": "terkonfirmasi", "ftd_ago": n - 1 - ftd, "ftd_gain": float(c[ftd] / c[ftd - 1] - 1) * 100,
                "warning": warn}
    if day <= 3:
        return {**base, "state": "percobaan"}
    if day <= FTD_WINDOW[1]:
        return {**base, "state": "jendela"}
    return {**base, "state": "koreksi"}  # day 10 passed without a follow-through: still a correction


FTD_TEXT = {
    "tren": "IHSG tidak sedang koreksi.",
    "koreksi": "IHSG sedang koreksi; belum ada tanda pemulihan yang terkonfirmasi.",
    "percobaan": "IHSG mencoba bangkit (hari {day}). Tunggu konfirmasi di hari ke-4 sampai ke-10.",
    "jendela": "Hari ke-{day} percobaan bangkit: menunggu satu hari naik kuat bervolume (follow-through).",
    "terkonfirmasi": "Pemulihan terkonfirmasi {when} (naik {ftd_gain}% bervolume).",
}


# ---------- breadth

def breadth(db: DB, market: str = "ID") -> dict:
    """How many of the covered stocks join the move: above their 50- and 200-day average, up today."""
    from .signals import snapshot

    rows = [snapshot(db, a) for a in STOCKS if a.country == market]
    rows = [s for s in rows if s and s.get("ma50") and s.get("ma200")]
    if not rows:
        return {"n": 0, "above50": None, "above200": None, "up_today": None}
    n = len(rows)
    return {"n": n,
            "above50": 100 * sum(1 for s in rows if s["price"] > s["ma50"]) / n,
            "above200": 100 * sum(1 for s in rows if s["price"] > s["ma200"]) / n,
            "up_today": 100 * sum(1 for s in rows if (s.get("chg1d") or 0) > 0) / n}


# ---------- exposure

def exposure(risk: str, ftd_state: str | None, above50: float | None, name: str = "IHSG",
             ftd_ago: int | None = None, above200: float | None = None) -> dict:
    """Most of the capital that may sit in stocks now, in percent, and the reason for each cut."""
    label, cap, posture = RISK[risk]
    why = [f"Hari distribusi: {label.lower()}"]
    if ftd_state in ("koreksi", "percobaan", "jendela"):
        if cap > 50:
            cap = 50
        why.append(f"{name} koreksi tanpa konfirmasi pemulihan")
    if ftd_state == "terkonfirmasi" and ftd_ago is not None and ftd_ago < 10 and cap > 75:
        cap = 75
        why.append("pemulihan baru terkonfirmasi: tambah porsi bertahap")
    if above200 is not None and above200 < 25 and cap > 75:
        cap = 75
        why.append(f"hanya {above200:.0f}% saham di atas rata-rata 200 hari")
    if above50 is not None and above50 < 30:
        cap = max(25, cap - 25)
        why.append(f"hanya {above50:.0f}% saham di atas rata-rata 50 hari")
    elif above50 is not None and above50 > 60 and ftd_state in ("tren", "terkonfirmasi") and risk == "normal":
        why.append("partisipasi luas")
    posture = ("Masuk normal" if cap >= 90 else "Masuk bertahap" if cap >= 70 else "Kurangi porsi saham" if cap >= 45
               else "Utamakan kas")
    return {"cap": cap, "posture": posture, "why": why}


INDEX_OF = {"ID": ("IHSG", "IHSG"), "US": ("SPX", "S&P 500")}


def market_condition(db: DB, market: str = "ID") -> dict | None:
    from .data.yahoo import load_bars

    key, name = INDEX_OF[market]
    b = load_bars(db, BY_KEY[key].symbol, "1d", 300)
    c, h, l, v = b["c"], b["h"], b["l"], b["v"]
    if len(c) < 60:
        return None
    # Today's bar before the close carries no volume yet: judge on finished days only.
    if v[-1] <= 0:
        c, h, l, v = c[:-1], h[:-1], l[:-1], v[:-1]
    ftd = follow_through(c, h, l, v)
    days = distribution_days(c, v, h)
    if ftd.get("state") == "terkonfirmasi":
        # A confirmed follow-through starts a new uptrend: distribution days before it no longer count (IBD).
        ftd_i = len(c) - 1 - ftd["ftd_ago"]
        days = [d for d in days if d["i"] > ftd_i]
    ma21 = float(np.mean(c[-21:]))
    ma50 = float(np.mean(c[-50:]))
    below = bool(c[-1] < ma21 or c[-1] < ma50)
    risk = dd_risk(days, below)
    br = breadth(db, market)
    ex = exposure(risk, ftd.get("state"), br.get("above50"), name, ftd.get("ftd_ago"), br.get("above200"))
    st = ftd.get("state")
    ago = ftd.get("ftd_ago")
    when = "hari ini" if ago == 0 else "kemarin" if ago == 1 else f"{ago} hari bursa lalu"
    ftd_text = FTD_TEXT[st].replace("IHSG", name).format(day=ftd.get("day"), when=when,
                                                          ftd_gain=fmt_num(ftd.get("ftd_gain") or 0, 1)) if st else None
    if st == "terkonfirmasi" and ftd.get("warning"):
        ftd_text += " Tapi IHSG kini di bawah titik terendah hari itu: waspada."
    return {
        "risk": {"key": risk, "label": RISK[risk][0]},
        "dd": {"d5": sum(1 for d in days if d["age"] <= 5), "d15": sum(1 for d in days if d["age"] <= 15), "d25": len(days),
               "ages": [d["age"] for d in days]},
        "ftd": {**ftd, "text": ftd_text},
        "breadth": br, "exposure": ex, "below_ma": below, "market": market, "index": name,
        "source": "Diadaptasi dari tradermonty/claude-trading-skills (MIT)",
    }


# ---------- crypto regime

# "oi" (open interest against price, from Hyperliquid) is ARAH's addition; the rest are the original six.
CRYPTO_WEIGHTS = {"trend": 25, "alt": 20, "dominance": 15, "funding": 15, "drawdown": 15, "momentum": 10, "oi": 10}
CRYPTO_ZONES = [(80, "Risk-on kuat"), (60, "Sehat"), (40, "Netral"), (20, "Melemah"), (0, "Risk-off")]


def _trend_score(c: np.ndarray) -> float | None:
    if len(c) < 220:
        return None
    ma50, ma200 = float(np.mean(c[-50:])), float(np.mean(c[-200:]))
    slope = float(np.mean(c[-200:]) / np.mean(c[-220:-20]) - 1)
    p = float(c[-1])
    s = 0.0
    s += 35 if p > ma200 else 0
    s += 25 if p > ma50 else 0
    s += 20 if ma50 > ma200 else 0
    s += 20 if slope > 0 else 0
    return s


def _funding_score(rate: float | None) -> float | None:
    """Average 8-hour funding: crowded longs (high positive) are a warning; deeply negative is contrarian-positive."""
    if rate is None:
        return None
    r = rate * 100  # percent per 8h
    if r > 0.05:
        return 20.0
    if r > 0.02:
        return 45.0
    if r >= -0.01:
        return 70.0
    if r >= -0.03:
        return 60.0
    return 75.0


def _drawdown_score(c: np.ndarray) -> tuple[float | None, float | None]:
    if len(c) < 200:
        return None, None
    dd = float(c[-1] / np.max(c[-365:]) - 1) * 100
    s = 85.0 if dd > -10 else 60.0 if dd > -25 else 35.0 if dd > -50 else 15.0
    return s, dd


def _dominance_score(series: list[float], btc_up: bool) -> float | None:
    if len(series) < 20:
        return None
    rising = series[-1] > series[0]
    if btc_up:
        return 60.0 if rising else 80.0
    return 20.0 if rising else 40.0


def crypto_score(btc: np.ndarray, eth: np.ndarray, funding: float | None, dominance: list[float],
                 alt: float | None = None, oi: float | None = None) -> dict:
    """alt: TOTAL3's share of TOTAL when a month of it is stored (else ETH against BTC stands in); oi: open interest
    against price."""
    parts: dict[str, float | None] = {}
    parts["trend"] = _trend_score(btc)
    if alt is not None:
        parts["alt"] = alt
    elif len(btc) > 60 and len(eth) > 60:
        n = min(len(btc), len(eth))
        ratio = eth[-n:] / btc[-n:]
        parts["alt"] = 75.0 if ratio[-1] > np.mean(ratio[-50:]) else 35.0
    else:
        parts["alt"] = None
    parts["dominance"] = _dominance_score(dominance, bool(len(btc) > 200 and btc[-1] > np.mean(btc[-200:])))
    parts["funding"] = _funding_score(funding)
    parts["drawdown"], dd = _drawdown_score(btc)
    if len(btc) > 31 and len(eth) > 31:
        up = sum(1 for x in (btc, eth) if x[-1] > x[-31])
        parts["momentum"] = {0: 10.0, 1: 50.0, 2: 90.0}[up]
    else:
        parts["momentum"] = None
    parts["oi"] = oi
    have = {k: v for k, v in parts.items() if v is not None}
    if not have:
        return {"score": None}
    total_w = sum(CRYPTO_WEIGHTS[k] for k in have)
    score = sum(v * CRYPTO_WEIGHTS[k] for k, v in have.items()) / total_w
    zone = next(z for lim, z in CRYPTO_ZONES if score >= lim)
    return {"score": round(score), "zone": zone, "parts": parts, "drawdown": dd,
            "weights": {k: round(CRYPTO_WEIGHTS[k] * 100 / total_w) for k in have}}


# Each input has a chain of public, keyless sources, tried in order. Binance answers 451 and Bybit 403 from some
# server locations (their terms restrict certain regions), so OKX, CoinPaprika and CoinLore stand behind them, and
# the owner's Cloudflare relay (deploy/cloudflare/worker.js) is the last try for Binance and CoinGecko.
def _funding_binance(d) -> dict:
    return {x["symbol"][:3]: float(x["lastFundingRate"]) for x in d if x.get("symbol") in ("BTCUSDT", "ETHUSDT")}


def _funding_okx(d) -> dict:
    row = (d.get("data") or [{}])[0]
    return {row["instId"][:3]: float(row["fundingRate"])} if row.get("fundingRate") not in (None, "") else {}


def _funding_hyperliquid(d) -> dict:
    from .data.crypto_extra import parse_hyperliquid

    return {c: v["funding"] * 8 for c, v in parse_hyperliquid(d).items()}  # hourly -> per 8 hours


def _funding_bybit(d) -> dict:
    rows = ((d.get("result") or {}).get("list") or [])
    return {r["symbol"][:3]: float(r["fundingRate"]) for r in rows if r.get("fundingRate")}


def _dom_coingecko(d) -> float:
    return float(d["data"]["market_cap_percentage"]["btc"])


def _dom_paprika(d) -> float:
    return float(d["bitcoin_dominance_percentage"])


def _dom_coinlore(d) -> float:
    return float(d[0]["btc_d"])


def _sources():
    from .data import relay

    rh = relay.headers()
    funding = [
        ("Binance", [("https://fapi.binance.com/fapi/v1/premiumIndex", {})], _funding_binance),
        ("OKX", [("https://www.okx.com/api/v5/public/funding-rate?instId=BTC-USDT-SWAP", {}),
                 ("https://www.okx.com/api/v5/public/funding-rate?instId=ETH-USDT-SWAP", {})], _funding_okx),
        ("Hyperliquid", [("https://api.hyperliquid.xyz/info", {}, {"type": "metaAndAssetCtxs"})], _funding_hyperliquid),
        ("Bybit", [("https://api.bybit.com/v5/market/tickers?category=linear&symbol=BTCUSDT", {}),
                   ("https://api.bybit.com/v5/market/tickers?category=linear&symbol=ETHUSDT", {})], _funding_bybit),
    ]
    dominance = [
        ("CoinGecko", "https://api.coingecko.com/api/v3/global", {}, _dom_coingecko),
        ("CoinPaprika", "https://api.coinpaprika.com/v1/global", {}, _dom_paprika),
        ("CoinLore", "https://api.coinlore.net/api/global/", {}, _dom_coinlore),
    ]
    if relay.ON:
        funding.append(("Binance via relay", [(relay.base("binance", "") + "/fapi/v1/premiumIndex", rh)], _funding_binance))
        dominance.append(("CoinGecko via relay", relay.base("coingecko", "") + "/api/v3/global", rh, _dom_coingecko))
    return funding, dominance


async def refresh_crypto_inputs(db: DB, force: bool = False) -> dict:
    """Funding and BTC dominance, at most once an hour. Returns, and stores, what each source answered, so the app
    can show which one is in use and why the others are not."""
    if not force and time.time() - (db.get("crypto_inputs_at") or 0) < 3600:
        return db.get("crypto_sources") or {}
    db.set("crypto_inputs_at", int(time.time()))
    funding_chain, dom_chain = _sources()
    report: dict = {"at": int(time.time()), "funding": [], "dominance": []}
    async with httpx.AsyncClient(timeout=15, headers={"User-Agent": "Mozilla/5.0"}) as client:
        for name, calls, parse in funding_chain:
            try:
                rates: dict = {}
                for call in calls:
                    url, hdr = call[0], call[1]
                    r = await (client.post(url, headers=hdr, json=call[2]) if len(call) > 2 else client.get(url, headers=hdr))
                    if r.status_code != 200:
                        raise RuntimeError(f"HTTP {r.status_code}")
                    rates |= parse(r.json())
                if not rates:
                    raise RuntimeError("tanpa angka")
                db.set("crypto_funding", {"at": int(time.time()), "avg": sum(rates.values()) / len(rates), "by": rates, "source": name})
                report["funding"].append({"source": name, "ok": True})
                break
            except Exception as e:
                report["funding"].append({"source": name, "ok": False, "error": str(e)[:80]})
        for name, url, hdr, parse in dom_chain:
            try:
                r = await client.get(url, headers=hdr)
                if r.status_code != 200:
                    raise RuntimeError(f"HTTP {r.status_code}")
                dom = parse(r.json())
            except Exception as e:
                report["dominance"].append({"source": name, "ok": False, "error": str(e)[:80]})
                continue
            # One series per source: their definitions differ by a few points, so they are never mixed.
            key = "btc_dominance:" + name.replace(" via relay", "")
            hist = [x for x in (db.get(key) or []) if time.time() - x["at"] < 40 * 86400]
            day = time.strftime("%Y-%m-%d")
            hist = [x for x in hist if x.get("day") != day] + [{"at": int(time.time()), "day": day, "v": dom}]
            db.set(key, hist[-40:])
            report["dominance"].append({"source": name, "ok": True})
        # Every reachable source keeps its own series; the score uses the longest, so a source that is briefly
        # rate-limited does not break the 30-day trend.
        lens = {n: len(db.get("btc_dominance:" + n) or []) for n in ("CoinGecko", "CoinPaprika", "CoinLore")}
        best = max(lens, key=lambda n: lens[n])
        if lens[best]:
            db.set("btc_dominance_source", best)
    db.set("crypto_sources", report)
    log.info("crypto inputs: %s", report)
    return report


def crypto_condition(db: DB) -> dict:
    from .data.yahoo import load_bars

    btc = load_bars(db, BY_KEY["BTC"].symbol, "1d", 400)["c"]
    eth = load_bars(db, BY_KEY["ETH"].symbol, "1d", 400)["c"]
    f = db.get("crypto_funding") or {}
    src = db.get("btc_dominance_source") or "CoinGecko"
    dom = [x["v"] for x in (db.get("btc_dominance:" + src) or [])][-31:]
    from .data.crypto_extra import alt_from_total3, oi_score

    alt, alt_info = alt_from_total3(db.get("crypto_macro_hist") or [])
    oi, oi_info = oi_score(db.get("crypto_oi_hist") or [])
    out = crypto_score(btc, eth, f.get("avg") if f and time.time() - f.get("at", 0) < 3 * 86400 else None, dom, alt, oi)
    out["alt_basis"] = "TOTAL3" if alt is not None else "ETH/BTC"
    out["alt_info"], out["oi_info"] = alt_info, oi_info
    m = db.get("crypto_macro") or {}
    out["macro"] = {k: m.get(k) for k in ("TOTAL", "TOTAL2", "TOTAL3", "OTHERS", "BTC.D")} | {"at": m.get("at"),
                    "days": len(db.get("crypto_macro_hist") or [])} if m else None
    hl = db.get("hyperliquid") or {}
    out["oi_now"] = {c: v["oi_usd"] for c, v in (hl.get("items") or {}).items()} or None
    out["oi_days"] = len(db.get("crypto_oi_hist") or [])
    ix = db.get("indodax") or {}
    out["idr"] = {"at": ix.get("at"), "items": ix.get("items")} if ix else None
    out["funding"] = f.get("avg")
    out["dominance"] = dom[-1] if dom else None
    out["dominance_days"] = len(dom)
    srcs = db.get("crypto_sources") or {}
    out["sources"] = {"funding": f.get("source"), "dominance": src if dom else None, "at": srcs.get("at"),
                      "tried": {k: srcs.get(k, []) for k in ("funding", "dominance")}}
    out["source"] = "Diadaptasi dari tradermonty/claude-trading-skills (MIT) dan trawangan (Apache-2.0)"
    return out
