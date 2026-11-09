"""Phase 1: honest AI / Shopify modes — no silent success outside local."""

import pytest
from app.core.config import Settings
from app.modules.generation.adapters.factory import get_llm_adapter
from app.modules.generation.adapters.mock_adapter import MockLLMAdapter
from app.modules.delivery.shopify.client import ShopifyClient


def test_factory_uses_mock_when_provider_is_mock_in_local(monkeypatch):
    monkeypatch.setattr(
        "app.modules.generation.adapters.factory.settings",
        Settings(ENVIRONMENT="local", AI_PROVIDER="mock", AI_ALLOW_MOCK_FALLBACK=True),
    )
    adapter = get_llm_adapter()
    assert isinstance(adapter, MockLLMAdapter)


def test_factory_fails_loud_without_key_outside_local(monkeypatch):
    monkeypatch.setattr(
        "app.modules.generation.adapters.factory.settings",
        Settings(
            ENVIRONMENT="staging",
            AI_PROVIDER="openai",
            AI_API_KEY=None,
            AI_ALLOW_MOCK_FALLBACK=True,  # ignored outside local
        ),
    )
    with pytest.raises(RuntimeError, match="AI_API_KEY is required"):
        get_llm_adapter()


def test_shopify_client_rejects_placeholder_token_outside_local(monkeypatch):
    monkeypatch.setattr(
        "app.modules.delivery.shopify.client.settings",
        Settings(ENVIRONMENT="staging", SHOPIFY_ALLOW_MOCK=True),
    )
    with pytest.raises(RuntimeError, match="mock mode is disabled"):
        ShopifyClient(shop_domain="real-store.myshopify.com", access_token="mock_token_x")


def test_shopify_client_allows_mock_in_local(monkeypatch):
    monkeypatch.setattr(
        "app.modules.delivery.shopify.client.settings",
        Settings(ENVIRONMENT="local", SHOPIFY_ALLOW_MOCK=True),
    )
    client = ShopifyClient(shop_domain="demo.myshopify.com", access_token="mock_token_x")
    assert client.is_mock_mode is True
