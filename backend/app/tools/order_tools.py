from __future__ import annotations

from typing import Any

from ..logger import get_logger
from ..order_service import get_order_by_order_id, get_orders_by_phone

log = get_logger("backend")


def get_order_status(order_id: str) -> dict[str, Any]:
    """Look up a single order by its ID. Real DB-backed tool."""
    order = get_order_by_order_id(order_id)
    if not order:
        return {"found": False, "message": f"No order found with ID {order_id}."}
    return {
        "found": True,
        "order_id": order.get("Order_ID"),
        "product": order.get("Product_Name"),
        "status": order.get("Status"),
        "tracking_number": order.get("Tracking_Number"),
        "estimated_delivery": order.get("Estimated_Delivery"),
        "actual_delivery": order.get("Actual_Delivery"),
    }


def find_orders_by_phone(phone: str) -> dict[str, Any]:
    """List orders linked to a phone number. Real DB-backed tool."""
    orders = get_orders_by_phone(phone)
    if not orders:
        return {"found": False, "message": f"No orders found for phone {phone}."}
    return {
        "found": True,
        "count": len(orders),
        "orders": [
            {
                "order_id": o.get("Order_ID"),
                "product": o.get("Product_Name"),
                "status": o.get("Status"),
                "estimated_delivery": o.get("Estimated_Delivery"),
            }
            for o in orders
        ],
    }
