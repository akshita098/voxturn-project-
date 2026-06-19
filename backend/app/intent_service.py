from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re

from .database import get_connection, initialize_database


@dataclass(frozen=True)
class IntentResult:
    intent: str
    language: str
    entities: dict[str, str | None]


def detect_intent(message: str) -> IntentResult:
    lower = message.lower()
    order_id = _extract_order_id(message)
    phone = _extract_phone(message)
    language = _detect_language(message)

    if _contains_any(lower, ["agent", "human", "person", "executive", "representative"]):
        intent = "human_agent"
    elif _contains_any(lower, ["complaint", "issue", "problem", "broken", "not working", "शिकायत", "समस्या"]):
        intent = "complaint_registration"
    elif _contains_any(lower, ["refund", "return", "वापस", "रिफंड"]):
        intent = "refund_policy"
    elif order_id or phone or _contains_any(lower, ["order", "status", "track", "tracking", "delivery", "कहाँ", "कहा", "ऑर्डर"]):
        intent = "order_tracking"
    else:
        intent = "unknown"

    return IntentResult(
        intent=intent,
        language=language,
        entities={"order_id": order_id, "phone": phone},
    )


def _extract_order_id(message: str) -> str | None:
    valid = _valid_order_ids()

    # 1. Explicit "ORD…" form (highest priority). If the exact ID isn't valid, the
    #    speech-to-text likely mangled a digit (e.g. "ORD500007" for "ORD50007"),
    #    so try to snap it to the nearest real order ID.
    match = re.search(r"\bORD[-\s]?\d{3,}\b", message, flags=re.IGNORECASE)
    if match:
        candidate = re.sub(r"[-\s]", "", match.group(0)).upper()
        if candidate in valid:
            return candidate
        fuzzy = _closest_order_id(candidate, valid)
        if fuzzy:
            return fuzzy

    # 2. Fallback: a bare/spoken number when there is order context. Normalize to
    #    ORD<digits>, accepting an exact or near (STT-error-tolerant) match.
    if not _contains_any(message.lower(), ["order", "ऑर्डर", "track", "tracking", "status", "delivery"]):
        return None

    for digits in re.findall(r"(?<!\d)\d{4,7}(?!\d)", message):
        candidate = f"ORD{digits}"
        if candidate in valid:
            return candidate
        fuzzy = _closest_order_id(candidate, valid)
        if fuzzy:
            return fuzzy
    return None


def _closest_order_id(candidate: str, valid: frozenset[str]) -> str | None:
    """Snap an STT-mangled ID to the nearest valid order ID.

    Compares the numeric portion by edit distance (STT typically inserts/changes a
    digit, e.g. "ORD500007" for "ORD50007"). Accepts the closest valid ID within 2
    edits; ties are broken by the longest shared trailing digits (the meaningful
    part of the ID), and only an unambiguous winner is returned — so a genuinely
    unknown ID is never silently mapped to a wrong order.
    """
    cand = re.sub(r"\D", "", candidate)
    if not cand:
        return None
    dist = {vid: _levenshtein(cand, re.sub(r"\D", "", vid)) for vid in valid}
    best_dist = min(dist.values())
    if best_dist > 2:
        return None
    tied = [vid for vid, d in dist.items() if d == best_dist]
    if len(tied) == 1:
        return tied[0]

    def shared_suffix(vid: str) -> int:
        n = 0
        for a, b in zip(reversed(cand), reversed(re.sub(r"\D", "", vid))):
            if a != b:
                break
            n += 1
        return n

    tied.sort(key=shared_suffix, reverse=True)
    if shared_suffix(tied[0]) > shared_suffix(tied[1]):
        return tied[0]
    return None  # still ambiguous — don't guess


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


@lru_cache(maxsize=1)
def _valid_order_ids() -> frozenset[str]:
    initialize_database()
    with get_connection() as conn:
        return frozenset(
            row["Order_ID"].upper()
            for row in conn.execute("SELECT Order_ID FROM customer_orders")
        )


def _extract_phone(message: str) -> str | None:
    match = re.search(r"(?<!\d)(?:\+91[-\s]?)?([6-9]\d{9})(?!\d)", message)
    return match.group(1) if match else None


def _detect_language(message: str) -> str:
    if re.search(r"[\u0A80-\u0AFF]", message):
        return "gu"
    if re.search(r"[\u0900-\u097F]", message):
        if _contains_any(message.lower(), ["majha", "maza", "kuthe", "sanga", "माझ", "कुठे", "सांगा"]):
            return "mr"
        return "hi"
    if _contains_any(message.lower(), ["mera", "ka status", "kaha", "batao", "aapka"]):
        return "hi"
    if _contains_any(message.lower(), ["majha", "maza", "kuthe", "sanga"]):
        return "mr"
    return "en"


def _contains_any(text: str, words: list[str]) -> bool:
    return any(word in text for word in words)
