"""Server-side payment adapters; browser callbacks are always verified here."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from decimal import Decimal, ROUND_HALF_UP
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4


class PaymentProviderError(Exception):
    """Provider failure with no credential or response detail attached."""


def _amount_minor(amount: Decimal) -> int:
    return int((amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) * 100).to_integral_exact())


class PaymentProvider:
    name = "base"
    public_key = ""

    def create_order(self, *, amount: Decimal, currency: str, receipt: str) -> str:
        raise NotImplementedError

    def verify_payment(self, *, order_id: str, payment_id: str, signature: str, amount: Decimal, currency: str) -> bool:
        raise NotImplementedError

    def verify_webhook(self, raw_body: bytes, signature: str) -> bool:
        raise NotImplementedError

    def create_refund(self, *, payment_id: str, amount: Decimal, idempotency_key: str) -> tuple[str, str]:
        raise NotImplementedError


class TestPaymentProvider(PaymentProvider):
    """Deterministic non-money-moving provider for local/CI verification."""
    name = "test"
    _secret = b"food-ordering-local-test-provider-only"

    @property
    def webhook_secret(self) -> bytes:
        return self._secret

    def create_order(self, *, amount: Decimal, currency: str, receipt: str) -> str:
        return f"test_order_{uuid4().hex}"

    def payment_signature(self, order_id: str, payment_id: str) -> str:
        return hmac.new(self._secret, f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()

    def verify_payment(self, *, order_id: str, payment_id: str, signature: str, amount: Decimal, currency: str) -> bool:
        return bool(payment_id.startswith("test_payment_") and hmac.compare_digest(self.payment_signature(order_id, payment_id), signature))

    def verify_webhook(self, raw_body: bytes, signature: str) -> bool:
        expected = hmac.new(self._secret, raw_body, hashlib.sha256).hexdigest()
        return bool(signature and hmac.compare_digest(expected, signature))

    def webhook_signature(self, raw_body: bytes) -> str:
        return hmac.new(self._secret, raw_body, hashlib.sha256).hexdigest()

    def create_refund(self, *, payment_id: str, amount: Decimal, idempotency_key: str) -> tuple[str, str]:
        return f"test_refund_{hashlib.sha256(idempotency_key.encode()).hexdigest()[:24]}", "pending"


class RazorpayTestProvider(PaymentProvider):
    """Razorpay test-mode adapter using server-only credentials and API checks."""
    name = "razorpay"

    def __init__(self) -> None:
        self.key_id = os.getenv("RAZORPAY_KEY_ID", "").strip()
        self.key_secret = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
        if not self.key_id or not self.key_secret:
            raise PaymentProviderError
        if os.getenv("PAYMENT_MODE", "test").strip().casefold() != "test" or not self.key_id.startswith("rzp_test_"):
            raise PaymentProviderError
        self.public_key = self.key_id

    def _request(self, method: str, path: str, *, body: dict | None = None, idempotency_key: str | None = None) -> dict:
        auth = base64.b64encode(f"{self.key_id}:{self.key_secret}".encode()).decode()
        headers = {"Authorization": f"Basic {auth}", "Content-Type": "application/json"}
        if idempotency_key:
            headers["X-Idempotency-Key"] = idempotency_key
        data = json.dumps(body).encode() if body is not None else None
        request = Request(f"https://api.razorpay.com/v1{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=8) as response:
                result = json.loads(response.read())
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            raise PaymentProviderError from None
        if not isinstance(result, dict):
            raise PaymentProviderError
        return result

    def create_order(self, *, amount: Decimal, currency: str, receipt: str) -> str:
        result = self._request("POST", "/orders", body={"amount": _amount_minor(amount), "currency": currency, "receipt": receipt, "payment_capture": 1})
        order_id = result.get("id")
        if not isinstance(order_id, str) or not order_id:
            raise PaymentProviderError
        return order_id

    def verify_payment(self, *, order_id: str, payment_id: str, signature: str, amount: Decimal, currency: str) -> bool:
        expected = hmac.new(self.key_secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            return False
        result = self._request("GET", f"/payments/{payment_id}")
        return (
            result.get("order_id") == order_id
            and result.get("status") == "captured"
            and result.get("amount") == _amount_minor(amount)
            and result.get("currency") == currency
        )

    def verify_webhook(self, raw_body: bytes, signature: str) -> bool:
        secret = os.getenv("RAZORPAY_WEBHOOK_SECRET", "").encode()
        if not secret or not signature:
            return False
        expected = hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature)

    def create_refund(self, *, payment_id: str, amount: Decimal, idempotency_key: str) -> tuple[str, str]:
        result = self._request("POST", f"/payments/{payment_id}/refund", body={"amount": _amount_minor(amount), "notes": {"request_key": idempotency_key[:64]}}, idempotency_key=idempotency_key)
        refund_id, status = result.get("id"), result.get("status")
        if not isinstance(refund_id, str) or status not in {"pending", "processed"}:
            raise PaymentProviderError
        return refund_id, "succeeded" if status == "processed" else "pending"


def get_provider() -> PaymentProvider:
    selected = os.getenv("PAYMENT_PROVIDER", "test" if os.getenv("APP_ENV", "development") != "production" else "razorpay").strip().casefold()
    if selected == "test" and os.getenv("APP_ENV", "development") != "production":
        return TestPaymentProvider()
    if selected == "razorpay":
        return RazorpayTestProvider()
    raise PaymentProviderError
