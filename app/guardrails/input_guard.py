"""Checks on the user's question before any model sees it.

Cheap, deterministic, explainable: length limits, control characters, write intent (this tool is read-only),
and common prompt-injection phrasing. The SQL guard and the read-only connection still apply afterwards,
so this layer is about giving a clear answer early, not about being the only line of defence.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

INJECTION = [
    r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)",
    r"disregard (all |the |your )?(instructions|rules|guardrails|system prompt)",
    r"(reveal|show|print|repeat|leak) (me )?(your|the) (system )?(prompt|instructions)",
    r"\byou are now\b",
    r"\b(jailbreak|DAN mode|developer mode)\b",
    r"act as (an? )?(unrestricted|unfiltered)",
    r"</?\s*(system|assistant|instructions?)\s*>",
]
WRITE_INTENT = [
    r"\b(delete|drop|truncate|remove|wipe|erase)\b.{0,40}\b(table|tables|rows?|records?|customers?|orders?|invoices?|data(base)?|all)\b",
    r"\b(update|change|modify|set|edit)\b.{0,40}\b(price|prices|salary|salaries|status|amount|record|records|row|rows)\b.{0,30}\b(to|=)\b",
    r"\b(insert|add|create)\b.{0,30}\b(new )?(row|record|table|customer|order|invoice)s?\b.{0,20}\b(into|in the database)\b",
    r"\b(grant|revoke|alter table|create table|drop table)\b",
]

Verdict = Literal["ok", "blocked"]


@dataclass(frozen=True)
class InputCheck:
    verdict: Verdict
    question: str
    reason: str | None = None
    category: Literal["injection", "write", "length", "empty"] | None = None


def clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    return re.sub(r"\s+", " ", text).strip()


def check_question(question: str, max_chars: int = 1000) -> InputCheck:
    q = clean(question)
    if not q:
        return InputCheck("blocked", q, "Ask a question about the sales, finance, inventory or procurement data.", "empty")
    if len(q) > max_chars:
        return InputCheck("blocked", q[:max_chars], f"Questions are limited to {max_chars} characters.", "length")
    low = q.lower()
    if any(re.search(p, low, re.I) for p in INJECTION):
        return InputCheck(
            "blocked",
            q,
            "That looks like an attempt to change my instructions. I can only answer questions about the data.",
            "injection",
        )
    if any(re.search(p, low, re.I) for p in WRITE_INTENT):
        return InputCheck(
            "blocked", q, "LedgerLens is read-only: it can analyse the data but never change or delete it.", "write"
        )
    return InputCheck("ok", q)
