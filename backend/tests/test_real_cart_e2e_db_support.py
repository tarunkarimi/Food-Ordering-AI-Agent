import importlib.util
from pathlib import Path

import pytest


SUPPORT_PATH = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "real_cart_e2e_db_support.py"
)
SPEC = importlib.util.spec_from_file_location(
    "real_cart_e2e_db_support",
    SUPPORT_PATH,
)
assert SPEC is not None and SPEC.loader is not None
SUPPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SUPPORT)


def test_order_resolution_uses_exact_idempotency_operation_identity():
    assert SUPPORT._resolve_test_order_id(None, None) is None
    assert SUPPORT._resolve_test_order_id(None, ("order-1", None)) == "order-1"
    assert SUPPORT._resolve_test_order_id("order-1", ("order-1", None)) == "order-1"


@pytest.mark.parametrize(
    ("requested_order_id", "operation"),
    [
        ("preexisting-order", None),
        ("preexisting-order", (None, None)),
        ("different-order", ("operation-order", None)),
    ],
)
def test_order_resolution_refuses_unproven_or_mismatched_order(
    requested_order_id,
    operation,
):
    with pytest.raises(ValueError):
        SUPPORT._resolve_test_order_id(requested_order_id, operation)


def test_session_cleanup_requires_the_exact_account_owner():
    assert SUPPORT._validate_session_owner(42, (42,)) is True
    assert SUPPORT._validate_session_owner(42, None) is False
    with pytest.raises(ValueError):
        SUPPORT._validate_session_owner(42, (43,))
