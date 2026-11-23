"""Sorotan AI: the analyst keeps reading the news and pushes what the owner should know now.

Every run (20 minutes by default) the stories that arrived since the last look, Indonesian and international, go to
the quick model together with today's market figures and the owner's stocks (watchlist and open picks). The model
picks at most two that matter now and writes one short notification for each; most runs it picks none.

  level 3  "Penting sekarang": goes out at once, also in the quiet hours
  level 2  "Perlu diketahui": goes out, but waits for the quiet hours like other market news

Costs are bounded: no call when nothing new came in, a daily cap on calls and on messages, and one message per story.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

from .agents import GROUND_RULES, _by, _text, world_lines
from .config import Settings
from .data.news import TOPICS, top_stories
from .db import DB
from .llm import BudgetExceeded, LLMError, chat_json
from .notif import WIB, once

log = logging.getLogger("arah.sorotan")

LOCAL_TOPICS = [t for t, (c, _) in TOPICS.items() if c == "ID"]
WORLD_TOPICS = [t for t, (c, _) in TOPICS.items() if c != "ID"]
MAX_STORIES = 24       # per run, local and international together
MAX_PER_RUN = 2
MAX_PER_DAY = 8        # messages
CALLS_PER_DAY = 40     # model calls
SEEN_KEEP = 800


def _day() -> str:
    return datetime.now(WIB).strftime("%Y-%m-%d")


def _count(db: DB, name: str) -> int:
    c = db.get(f"sorotan_{name}") or {}
    return c.get("n", 0) if c.get("day") == _day() else 0


def _bump(db: DB, name: str, n: int = 1) -> None:
    db.set(f"sorotan_{name}", {"day": _day(), "n": _count(db, name) + n})


def fresh_stories(db: DB, max_age_h: int = 6) -> list[dict]:
    """Stories from the last hours that this watch has not read yet, half local and half international at most,
    best first. Seen headline ids are remembered so a story is judged once (unless a new outlet's headline leads it)."""
    seen = set(db.get("sorotan_seen") or [])
    local = [s for s in top_stories(db, LOCAL_TOPICS, limit=30, max_age_h=max_age_h) if s["id"] not in seen]
    world = [s for s in top_stories(db, WORLD_TOPICS, limit=30, max_age_h=max_age_h) if s["id"] not in seen]
    half = MAX_STORIES // 2
    pick = local[:half] + world[:half]
    pick += (local[half:] + world[half:])[: MAX_STORIES - len(pick)]
    return pick


def _mark_seen(db: DB, stories: list[dict]) -> None:
    seen = (db.get("sorotan_seen") or []) + [s["id"] for s in stories]
    db.set("sorotan_seen", seen[-SEEN_KEEP:])


def owner_stocks(db: DB) -> list[str]:
    keys = list(db.get("watchlist") or [])
    try:
        keys += [r["asset"] for r in db.q("SELECT DISTINCT asset FROM picks_ledger WHERE status='open'")]
    except Exception:  # an older database without the ledger
        pass
    return list(dict.fromkeys(keys))[:30]


def recent(db: DB, hours: int = 24) -> list[dict]:
    return [e for e in (db.get("sorotan_log") or []) if time.time() - e.get("at", 0) < hours * 3600]


def build_prompt(db: DB, stories: list[dict], lang: str) -> tuple[str, str, dict[str, dict]]:
    nmap = {f"N{i}": s for i, s in enumerate(stories, 1)}
    wlines, _ = world_lines(db, {})
    sent = recent(db)
    system = (
        "You are the duty analyst who decides whether to wake the owner's phone. The owner is an Indonesian retail "
        "investor in Indonesian and US stocks, the rupiah, gold and bitcoin. A notification interrupts them, so send one "
        "only for news that changes what they should know or do today: central bank or government decisions, big "
        "surprises in inflation, jobs or growth data, sharp moves in the rupiah, IHSG, Wall Street, oil or gold, war, "
        "sanctions or tariffs that hit markets, index changes, trading halts, defaults, and material news about the "
        "owner's own stocks. Routine market wraps, opinion pieces, previews and small daily moves are not worth it. "
        "Most of the time the right answer is no notification. " + GROUND_RULES
    )
    user = (
        "Market figures now:\n" + ("\n".join(wlines) or "(none)")
        + "\n\nOwner's stocks: " + (", ".join(owner_stocks(db)) or "(none)")
        + "\n\nAlready sent in the last 24 hours (do not repeat these stories):\n"
        + ("\n".join(f"- {e['title']}" for e in sent) or "(none)")
        + "\n\nNew stories, most important first. Scope ID is Indonesia, the rest is international. "
        "'(+N other outlets)' means the story is widely confirmed:\n"
        + "\n".join(f"{k} | {'ID' if s['country'] == 'ID' else 'INTL ' + s['country']} | {_by(s)} | {s['title']}"
                    for k, s in nmap.items())
        + f"\n\nReturn JSON: {{\"alerts\": [at most {MAX_PER_RUN} of {{\"refs\": [story ids], \"scope\": \"ID\"|\"INTL\", "
        "\"level\": 3 (needs attention now: a decision or shock that moves the owner's markets today) or 2 (worth "
        "knowing today), \"title\": {id,en} (at most 60 characters, says what happened), \"body\": {id,en} (at most two "
        "short sentences: what happened and what it means for IHSG, the rupiah, US stocks, gold, bitcoin or the owner's "
        "stocks, and which way)}]}. Return {\"alerts\": []} when nothing is worth a notification."
    )
    return system, user, nmap


def clean_alerts(raw: dict, nmap: dict[str, dict]) -> list[dict]:
    out = []
    for a in (raw.get("alerts") if isinstance(raw.get("alerts"), list) else [])[:MAX_PER_RUN]:
        if not isinstance(a, dict):
            continue
        refs = [r for r in a.get("refs") or [] if isinstance(r, str) and r in nmap] if isinstance(a.get("refs"), list) else []
        title, body = _text(a.get("title")), _text(a.get("body"))
        level = a.get("level")
        if not refs or not title or not body or level not in (2, 3):
            continue
        lead = nmap[refs[0]]
        scope = "ID" if lead["country"] == "ID" else "INTL"
        out.append({"level": level, "scope": scope, "title": title, "body": body, "story": lead["id"],
                    "sources": [{"title": nmap[r]["title"], "source": nmap[r]["source"], "url": nmap[r]["url"]} for r in refs[:3]]})
    return out


def headline(alert: dict, lang: str) -> tuple[str, str]:
    """Push title and body. The title says how urgent and where: "Penting · Indonesia: BI pangkas suku bunga"."""
    idn = lang == "id"
    tag = ("Penting" if idn else "Urgent") if alert["level"] == 3 else ("Sorotan" if idn else "Watch")
    where = "Indonesia" if alert["scope"] == "ID" else "Global"
    return f"{tag} · {where}: {alert['title'][lang]}", alert["body"][lang]


async def scan(db: DB, settings: Settings, send) -> list[dict]:
    """One look at the news. `send(alert, title, body)` delivers a chosen alert; returns the alerts sent."""
    if not settings.llm_enabled:
        return []
    if _count(db, "calls") >= CALLS_PER_DAY or _count(db, "sent") >= MAX_PER_DAY:
        return []
    stories = fresh_stories(db)
    if not stories:
        return []
    lang = db.get("lang", "id")
    system, user, nmap = build_prompt(db, stories, lang)
    _bump(db, "calls")
    try:
        raw = await chat_json(db, settings, "sorotan", system, user, deep=False, max_tokens=1500, temperature=0.2)
    except (LLMError, BudgetExceeded) as e:
        log.warning("sorotan skipped: %s", e)
        return []  # stories stay unseen, so the next run reads them again
    _mark_seen(db, stories)
    sent = []
    for alert in clean_alerts(raw, nmap):
        if _count(db, "sent") >= MAX_PER_DAY or not once(db, f"sorotan:{alert['story']}", ttl=3 * 86400):
            continue
        title, body = headline(alert, lang)
        await send(alert, title, body)
        _bump(db, "sent")
        log_entry = {"at": int(time.time()), "level": alert["level"], "scope": alert["scope"], "title": alert["title"]["en"],
                     "text": {"title": alert["title"], "body": alert["body"]}, "sources": alert["sources"]}
        db.set("sorotan_log", ((db.get("sorotan_log") or []) + [log_entry])[-50:])
        sent.append(alert)
    return sent
