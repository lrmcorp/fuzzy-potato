"""Riset edge: does a simple setup on the covered stocks beat an ordinary day?

A light version of the edge pipeline in tradermonty/claude-trading-skills (MIT; edge-candidate-agent,
edge-signal-aggregator): each setup is a rule on the daily bars, tested on ARAH's own history. For every day a setup
fires, the return from that close to the close 5 and 21 trading days later is measured and compared with the same
measure over all days of the same stocks (the baseline). The result is split by the market's own trend (its index
above or below the 200-day average), because a setup often works in one regime and not the other.

Honest limits, shown on the page: past data only, no costs or slippage, overlapping windows make samples look larger
than they are, and the universe is today's covered stocks (survivorship).
"""
from __future__ import annotations

import time

import numpy as np

from .data.yahoo import load_bars
from .db import DB
from .universe import BY_KEY, STOCKS

HORIZONS = (5, 21)
MIN_N = 30
SETUPS = {
    "pullback": ("Koreksi dalam tren naik", "Harga di atas rata-rata 200 hari, tapi di bawah rata-rata 20 hari dan RSI di bawah 40."),
    "breakout": ("Tembus tertinggi 20 hari", "Harga tutup di atas penutupan tertinggi 20 hari sebelumnya, volume 1,5x rata-rata."),
    "turun3": ("Turun 3 hari dalam tren naik", "Tiga hari turun berturut-turut sementara harga masih di atas rata-rata 200 hari."),
    "puncak": ("Dekat puncak setahun", "Harga dalam 3% dari tertinggi setahun dan rata-rata 50 hari di atas rata-rata 200 hari."),
    "jenuh_jual": ("Jenuh jual", "RSI 14 hari di bawah 30, apa pun trennya."),
}


def _ma(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        cs = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def _rsi(c: np.ndarray, n: int = 14) -> np.ndarray:
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    d = np.diff(c)
    up, dn = np.where(d > 0, d, 0.0), np.where(d < 0, -d, 0.0)
    au, ad = up[:n].mean(), dn[:n].mean()
    for i in range(n, len(d) + 1):
        if i > n:
            au = (au * (n - 1) + up[i - 1]) / n
            ad = (ad * (n - 1) + dn[i - 1]) / n
        out[i] = 100.0 if ad == 0 else 100 - 100 / (1 + au / ad)
    return out


def signals(c: np.ndarray, v: np.ndarray) -> dict[str, np.ndarray]:
    """Boolean arrays, one per setup, true on the close where the setup fires. Uses only data up to that close."""
    ma20, ma50, ma200 = _ma(c, 20), _ma(c, 50), _ma(c, 200)
    rsi = _rsi(c)
    n = len(c)
    prev_hi20 = np.full(n, np.nan)
    vavg20 = np.full(n, np.nan)
    hi252 = np.full(n, np.nan)
    for i in range(20, n):
        prev_hi20[i] = c[i - 20:i].max()
        vavg20[i] = v[i - 20:i].mean()
    for i in range(251, n):
        hi252[i] = c[i - 251:i + 1].max()
    down = np.zeros(n, bool)
    down[3:] = (c[3:] < c[2:-1]) & (c[2:-1] < c[1:-2]) & (c[1:-2] < c[:-3])
    with np.errstate(invalid="ignore"):
        return {
            "pullback": (c > ma200) & (c < ma20) & (rsi < 40),
            "breakout": (c > prev_hi20) & (v > 1.5 * vavg20) & (vavg20 > 0),
            "turun3": down & (c > ma200),
            "puncak": (c >= 0.97 * hi252) & (ma50 > ma200),
            "jenuh_jual": rsi < 30,
        }


def forward(c: np.ndarray, h: int) -> np.ndarray:
    out = np.full(len(c), np.nan)
    out[:-h] = (c[h:] / c[:-h] - 1) * 100
    return out


def _stats(x: np.ndarray) -> dict | None:
    x = x[~np.isnan(x)]
    if len(x) == 0:
        return None
    return {"n": int(len(x)), "avg": float(np.mean(x)), "median": float(np.median(x)), "hit": float(np.mean(x > 0) * 100),
            "sd": float(np.std(x))}


def confidence(edge: float | None, st: dict | None, h: int) -> dict | None:
    """Overlapping h-day windows are not independent, so the sample counts as n / h. |t| >= 2 reads as convincing."""
    if edge is None or not st or not st["sd"]:
        return None
    n_eff = max(1.0, st["n"] / h)
    t = edge / (st["sd"] / np.sqrt(n_eff))
    return {"t": round(float(t), 2), "n_eff": int(n_eff), "label": "meyakinkan" if abs(t) >= 2 else "belum meyakinkan"}


def research(db: DB, market: str) -> dict:
    """Per setup and horizon: the setup's stats, the baseline, the edge, and the split by the index's trend."""
    index = BY_KEY["IHSG" if market == "ID" else "SPX"]
    ib = load_bars(db, index.symbol, "1d", 3000)
    idx_up = dict(zip(ib["ts"].tolist(), (ib["c"] > _ma(ib["c"], 200)).tolist()))
    pooled = {s: {h: {"all": [], "up": [], "down": []} for h in HORIZONS} for s in SETUPS}
    base = {h: {"all": [], "up": [], "down": []} for h in HORIZONS}
    today: dict[str, list[str]] = {s: [] for s in SETUPS}
    for a in STOCKS:
        if a.country != market:
            continue
        b = load_bars(db, a.symbol, "1d", 3000)
        c, v, ts = b["c"], b["v"], b["ts"]
        if len(c) < 260:
            continue
        sig = signals(c, v)
        regime = np.array([idx_up.get(t) for t in ts.tolist()], dtype=object)
        up_mask = regime == True  # noqa: E712 (None means the index had no bar that day)
        dn_mask = regime == False  # noqa: E712
        for h in HORIZONS:
            f = forward(c, h)
            base[h]["all"].append(f[200:])
            base[h]["up"].append(f[200:][up_mask[200:]])
            base[h]["down"].append(f[200:][dn_mask[200:]])
            for s, m in sig.items():
                m = m.copy()
                m[:200] = False
                pooled[s][h]["all"].append(f[m])
                pooled[s][h]["up"].append(f[m & up_mask])
                pooled[s][h]["down"].append(f[m & dn_mask])
        for s, m in sig.items():
            if m[-1]:
                today[s].append(a.key)
    cat = lambda xs: np.concatenate(xs) if xs else np.array([])
    out = []
    for s, (name, rule) in SETUPS.items():
        row = {"key": s, "name": name, "rule": rule, "today": today[s], "h": {}}
        for h in HORIZONS:
            st = {k: _stats(cat(pooled[s][h][k])) for k in ("all", "up", "down")}
            bs = {k: _stats(cat(base[h][k])) for k in ("all", "up", "down")}
            edge = {k: (st[k]["avg"] - bs[k]["avg"]) if st[k] and bs[k] else None for k in st}
            row["h"][str(h)] = {"setup": st, "base": bs, "edge": edge,
                                "conf": {k: confidence(edge[k], st[k], h) for k in st},
                                "enough": bool(st["all"] and st["all"]["n"] >= MIN_N)}
        out.append(row)
    return {"market": market, "at": int(time.time()), "setups": out, "horizons": list(HORIZONS),
            "index": "IHSG" if market == "ID" else "S&P 500",
            "source": "Diadaptasi dari tradermonty/claude-trading-skills (MIT)"}


def report(db: DB, max_age: int = 20 * 3600) -> dict:
    """Cached for most of a day: the history changes once a day."""
    hit = db.get("edge_report")
    if hit and time.time() - hit.get("at", 0) < max_age:
        return hit
    rep = {"at": int(time.time()), "ID": research(db, "ID"), "US": research(db, "US")}
    db.set("edge_report", rep)
    return rep
