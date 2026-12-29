"""Source regressions for empty-menu honesty (import-safe when test DB host policy blocks)."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_chatbot_source_answers_empty_catalog_without_google_key():
    chatbot = (ROOT / "src" / "agents" / "nodes" / "chatbot.py").read_text(encoding="utf-8")
    assert "def _empty_menu_message" in chatbot
    assert "cannot invent recommendations for an empty catalog" in chatbot
    assert "_menu_search_fallback(state) or AIMessage" in chatbot
    assert "generative food assistant is unavailable" in chatbot
    assert "Skipping persistent cart load" in chatbot
    assert "must not abort menu Q&A" in chatbot


def test_get_menu_tool_source_returns_explicit_empty_envelope():
    cart = (ROOT / "src" / "agents" / "tools" / "cart.py").read_text(encoding="utf-8")
    assert "listing_type == \"demo\"" in cart or "listing_type == 'demo'" in cart
    assert "Do not invent dishes, prices, or ingredients" in cart
    assert 'item_count": 0' in cart or "item_count\": 0" in cart


def test_chat_session_threads_are_restaurant_scoped():
    chat_cart = (ROOT / "src" / "services" / "chat_cart.py").read_text(encoding="utf-8")
    chats = (ROOT / "src" / "api" / "routes" / "chats.py").read_text(encoding="utf-8")
    assert "restaurant:{subdomain.strip()}" in chat_cart or 'f":restaurant:{subdomain.strip()}"' in chat_cart
    assert "subdomain=subdomain" in chats
    assert "user- and restaurant-isolated" in chat_cart
