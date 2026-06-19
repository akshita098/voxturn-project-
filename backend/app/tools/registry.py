from __future__ import annotations

from typing import Any, Callable

from ..logger import get_logger
from .order_tools import find_orders_by_phone, get_order_status
from .support_tools import (
    create_ticket,
    request_refund,
    send_email,
    transfer_to_human,
)

log = get_logger("backend")

# name -> python callable
_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "get_order_status": get_order_status,
    "find_orders_by_phone": find_orders_by_phone,
    "create_ticket": create_ticket,
    "send_email": send_email,
    "request_refund": request_refund,
    "transfer_to_human": transfer_to_human,
}

# OpenAI-style function schemas. Used both for native tool-calling and to render
# the available-tools section of the agent prompt for models without it.
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_order_status",
            "description": "Look up the status, tracking number and delivery dates of a single order by its order ID (e.g. ORD50001).",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string", "description": "The order ID, e.g. ORD50001."}
                },
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_orders_by_phone",
            "description": "Find all orders associated with a customer's phone number when no order ID is known.",
            "parameters": {
                "type": "object",
                "properties": {
                    "phone": {"type": "string", "description": "Customer phone number (digits)."}
                },
                "required": ["phone"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_ticket",
            "description": "Create a support ticket for a complaint or issue the customer reports.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string", "description": "Related order ID, if any."},
                    "issue": {"type": "string", "description": "Short description of the problem."},
                    "priority": {"type": "string", "enum": ["low", "normal", "high"]},
                },
                "required": ["issue"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_email",
            "description": "Send the customer an email confirmation or summary.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "Recipient email address."},
                    "subject": {"type": "string"},
                    "body": {"type": "string"},
                },
                "required": ["to", "subject", "body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_refund",
            "description": "Initiate a refund request for an order.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "transfer_to_human",
            "description": "Escalate the conversation to a human support agent when the customer asks or the issue cannot be resolved.",
            "parameters": {
                "type": "object",
                "properties": {"reason": {"type": "string"}},
                "required": [],
            },
        },
    },
]


def list_tool_names() -> list[str]:
    return list(_HANDLERS.keys())


def dispatch_tool(name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
    """Execute a tool by name with keyword arguments; never raises."""
    handler = _HANDLERS.get(name)
    if handler is None:
        return {"ok": False, "error": f"Unknown tool: {name}"}
    args = arguments or {}
    try:
        result = handler(**args)
        log.info("tool %s args=%s -> %s", name, args, result)
        return result
    except TypeError as exc:
        return {"ok": False, "error": f"Bad arguments for {name}: {exc}"}
    except Exception as exc:  # defensive: a tool failure must not crash the turn
        log.exception("tool %s failed", name)
        return {"ok": False, "error": str(exc)}
