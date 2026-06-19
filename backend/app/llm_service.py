from __future__ import annotations

from typing import Any
import requests

from .config import LLAMA_BASE_URL, LLAMA_MODEL


def generate_order_response(message: str, order: dict[str, Any], language: str) -> str:
    fallback = _template_order_response(order, language)
    if not LLAMA_BASE_URL:
        return fallback

    prompt = (
        "You are Voxturn, a customer support text agent. "
        "Answer briefly and naturally. Do not invent data.\n\n"
        f"Customer message: {message}\n"
        f"Language code: {language}\n"
        f"Order data: {order}\n\n"
        "Write the customer reply only."
    )
    return _call_llama(prompt, fallback)


def generate_missing_entity_response(language: str) -> str:
    by_lang = {
        "hi": "Kripya apna order ID ya registered phone number batayein.",
        "mr": "Kripaya tumcha order ID kinva registered phone number sanga.",
        "gu": "Kripya tamaro order ID athva registered phone number janavo.",
    }
    return by_lang.get(language, "Please share your order ID or registered phone number.")


def generate_not_found_response(language: str) -> str:
    by_lang = {
        "hi": "Mujhe is order ya phone number se koi record nahi mila. Kripya details dobara check karke batayein.",
        "mr": "Mala ya order kinva phone number cha record sapadla nahi. Kripaya punha tapasun sanga.",
        "gu": "Mane aa order athva phone number no koi record na malyo. Kripya feethi tapasine janavo.",
    }
    return by_lang.get(
        language,
        "I could not find an order with those details. Please check and share the order ID or registered phone number again.",
    )


def generate_simple_response(intent: str, language: str) -> str:
    responses = {
        "human_agent": {
            "hi": "Main aapki call human support agent ko transfer karne ke liye mark kar raha hoon.",
            "en": "I am marking this conversation for transfer to a human support agent.",
        },
        "complaint_registration": {
            "hi": "Main aapki complaint register kar sakta hoon. Kripya order ID aur problem short mein batayein.",
            "en": "I can register your complaint. Please share your order ID and briefly describe the issue.",
        },
        "refund_policy": {
            "hi": "Refund ke liye order ID aur return reason chahiye. Kripya dono details share karein.",
            "en": "For a refund request, please share your order ID and return reason.",
        },
        "unknown": {
            "hi": "Main order tracking, complaint, refund aur human agent support mein help kar sakta hoon.",
            "en": "I can help with order tracking, complaints, refunds, and human agent support.",
        },
    }
    return responses.get(intent, responses["unknown"]).get(language, responses.get(intent, responses["unknown"])["en"])


def _template_order_response(order: dict[str, Any], language: str) -> str:
    status = order.get("Status") or "not available"
    product = order.get("Product_Name") or "your product"
    order_id = order.get("Order_ID") or "your order"
    tracking = order.get("Tracking_Number")
    eta = order.get("Estimated_Delivery")
    actual = order.get("Actual_Delivery")

    if language == "hi":
        parts = [f"Aapka {product} order {order_id} ka status {status} hai."]
        if tracking:
            parts.append(f"Tracking number {tracking} hai.")
        if actual:
            parts.append(f"Actual delivery date {actual} hai.")
        elif eta:
            parts.append(f"Estimated delivery {eta} hai.")
        return " ".join(parts)

    parts = [f"Your {product} order {order_id} is currently {status}."]
    if tracking:
        parts.append(f"The tracking number is {tracking}.")
    if actual:
        parts.append(f"It was delivered on {actual}.")
    elif eta:
        parts.append(f"The estimated delivery date is {eta}.")
    return " ".join(parts)


def _call_llama(prompt: str, fallback: str) -> str:
    try:
        response = requests.post(
            f"{LLAMA_BASE_URL}/chat/completions",
            json={
                "model": LLAMA_MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.2,
                "max_tokens": 120,
            },
            timeout=15,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"].strip()
        return content or fallback
    except Exception:
        return fallback
