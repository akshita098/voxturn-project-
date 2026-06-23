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
    elif order_id or phone or _contains_any(
        lower,
        [
            "order",
            "status",
            "track",
            "tracking",
            "delivery",
            "delivered",
            "transit",
            "shipped",
            "dispatch",
            "address",
            "date",
            "when",
            "amount",
            "package",
            "कहाँ",
            "कहा",
            "ऑर्डर",
        ],
    ):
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
        # Spoken ID not in DB and no unambiguous fuzzy match — return as-is so the
        # caller gets a deterministic "order not found" instead of a hallucination.
        return candidate

    # 2. Fallback: a bare/spoken number when there is order context. Normalize to
    #    ORD<digits>, accepting an exact or near (STT-error-tolerant) match.
    if not _contains_any(message.lower(), ["order", "ऑर्डर", "track", "tracking", "status", "delivery"]):
        return None

    spoken: str | None = None
    for digits in re.findall(r"(?<!\d)\d{4,7}(?!\d)", message):
        candidate = f"ORD{digits}"
        spoken = candidate
        if candidate in valid:
            return candidate
        fuzzy = _closest_order_id(candidate, valid)
        if fuzzy:
            return fuzzy
    return spoken


def resolve_order_id(order_id: str) -> str:
    """Normalize and fuzzy-resolve an order ID against the database."""
    candidate = order_id.strip().upper()
    resolved = _extract_order_id(f"order {candidate}")
    return resolved or candidate


def _closest_order_id(candidate: str, valid: frozenset[str]) -> str | None:
    """Snap an STT-mangled ID to a valid order ID — but only when unambiguous.

    Order IDs are "ORD" + 5 digits and differ in their trailing digits (the part a
    caller stresses), while phone STT typically corrupts/inserts the leading or
    middle zeros (e.g. "ORD5000013" or "ORD500013" for ORD50013). So we match on
    the longest run of matching *trailing* digits: the valid ID sharing the most
    trailing digits with the spoken number wins, provided it shares at least two
    (enough to identify a real order) and the winner is unique. Ties are broken by
    edit distance; anything still ambiguous returns None so the agent asks the
    caller to confirm rather than fetching the WRONG order."""
    cand = re.sub(r"\D", "", candidate)
    if not cand:
        return None

    # Map numeric portion -> original ID.
    by_num = {re.sub(r"\D", "", vid): vid for vid in valid}
    if cand in by_num:
        return by_num[cand]

    def trailing_match(a: str, b: str) -> int:
        n = 0
        for x, y in zip(reversed(a), reversed(b)):
            if x != y:
                break
            n += 1
        return n

    scored = {num: trailing_match(cand, num) for num in by_num}
    best = max(scored.values())
    if best < 2:
        return None  # too little signal — don't guess

    tied = [num for num, s in scored.items() if s == best]
    if len(tied) > 1:
        # Same trailing run on multiple IDs — break by overall edit distance.
        dist = {num: _levenshtein(cand, num) for num in tied}
        nearest = min(dist.values())
        winners = [num for num, d in dist.items() if d == nearest]
        if len(winners) != 1:
            return None  # still ambiguous — ask the caller to confirm
        return by_num[winners[0]]
    return by_num[tied[0]]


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
