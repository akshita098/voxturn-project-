from __future__ import annotations

from typing import Any

from ..logger import get_logger

log = get_logger("backend")

# ─────────────────────────────────────────────────────────────────────────────
# Integration tool STUBS.
#
# These return a static, successful-looking response so the agent can complete a
# conversation end-to-end today. When real systems/credentials are available,
# replace each body with the actual API call (e.g. a helpdesk API for tickets, an
# SMTP/provider client for email). The function signature, schema and the agent's
# usage stay identical, so swapping in the real call is a localized change.
# ─────────────────────────────────────────────────────────────────────────────


def create_ticket(order_id: str | None = None, issue: str = "", priority: str = "normal") -> dict[str, Any]:
    """Create a support ticket. STUB — returns a static reference id."""
    log.info("STUB create_ticket order_id=%s priority=%s issue=%s", order_id, priority, issue)
    return {
        "ok": True,
        "ticket_id": "TKT-PENDING",
        "message": (
            "A support ticket has been created and our team will follow up. "
            "(Ticketing system not yet connected — this is a placeholder confirmation.)"
        ),
    }


def send_email(to: str = "", subject: str = "", body: str = "") -> dict[str, Any]:
    """Send a transactional email. STUB — does not actually send."""
    log.info("STUB send_email to=%s subject=%s", to, subject)
    return {
        "ok": True,
        "message": (
            "An email confirmation has been queued. "
            "(Email provider not yet connected — this is a placeholder confirmation.)"
        ),
    }


def request_refund(order_id: str, reason: str = "") -> dict[str, Any]:
    """Initiate a refund request. STUB — returns a static acknowledgement."""
    log.info("STUB request_refund order_id=%s reason=%s", order_id, reason)
    return {
        "ok": True,
        "refund_id": "RF-PENDING",
        "message": (
            f"A refund request for order {order_id} has been recorded and is under review. "
            "(Refund/payments system not yet connected — this is a placeholder confirmation.)"
        ),
    }


def transfer_to_human(reason: str = "") -> dict[str, Any]:
    """Escalate the conversation to a human agent. STUB."""
    log.info("STUB transfer_to_human reason=%s", reason)
    return {
        "ok": True,
        "message": (
            "I'm connecting you to a human support agent. "
            "(Live-agent routing not yet connected — this is a placeholder confirmation.)"
        ),
    }
