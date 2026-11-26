"""FAKTA, INFERENSI or SPEKULASI for each sentence of an analysis text (idea from trawangan, Apache-2.0).

A rule, not a model: a sentence with hedging or future words is speculation; one that explains or interprets
(because, signals, weighs on) is inference; the rest, when it carries a number or a reported event, is fact. The AI
is asked to keep the three in separate sentences, which is what makes the rule work.
"""
from __future__ import annotations

import re

SPEC = ("bisa", "dapat", "mungkin", "kemungkinan", "berpotensi", "diperkirakan", "diprediksi", "akan", "jika", "bila",
        "apabila", "seandainya", "berisiko", "rawan", "could", "may", "might", "likely", "expected", "will", "if",
        "would", "risk of", "potential")
INFER = ("karena", "sehingga", "menandakan", "menunjukkan", "berarti", "akibat", "membuat", "mendorong", "menekan",
         "mendukung", "memicu", "dipicu", "menahan", "artinya", "pertanda", "because", "so that", "suggests", "signals",
         "means", "indicates", "driven by", "weighs on", "supports", "pushes", "lifts", "as a result")
LABELS = {"fakta": "FAKTA", "inferensi": "INFERENSI", "spekulasi": "SPEKULASI"}


def _has(words: tuple[str, ...], s: str) -> bool:
    low = " " + re.sub(r"[^\w\s]", " ", s.lower()) + " "
    return any(f" {w} " in low for w in words)


def classify(sentence: str) -> str:
    if _has(SPEC, sentence):
        return "spekulasi"
    if _has(INFER, sentence):
        return "inferensi"
    return "fakta" if re.search(r"\d", sentence) or len(sentence.split()) >= 4 else "inferensi"


def split(text: str) -> list[str]:
    """Sentences, keeping decimal commas and thousand dots (5.311,36) inside numbers."""
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", (text or "").strip())
    return [p.strip() for p in parts if p.strip()]


def label(text: str) -> list[dict]:
    return [{"kind": classify(s), "text": s} for s in split(text)]
