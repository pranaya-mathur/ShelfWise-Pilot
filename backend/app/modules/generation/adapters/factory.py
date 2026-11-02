import logging
from typing import Optional
from app.core.config import settings
from app.modules.generation.adapters.base import LLMAdapter
from app.modules.generation.adapters.openai_adapter import OpenAIAdapter
from app.modules.generation.adapters.gemini_adapter import GeminiAdapter
from app.modules.generation.adapters.bedrock_adapter import BedrockAdapter
from app.modules.generation.adapters.mock_adapter import MockLLMAdapter

logger = logging.getLogger(__name__)


def get_llm_adapter(
    provider: Optional[str] = None,
    model_id: Optional[str] = None,
) -> LLMAdapter:
    """
    Factory function resolving provider-neutral LLM adapter instance.
    Falls back gracefully to MockLLMAdapter if external credentials are not configured.
    """
    selected_provider = (provider or settings.AI_PROVIDER).lower().strip()
    selected_model = model_id or settings.AI_MODEL_ID

    if selected_provider == "openai":
        if settings.AI_API_KEY:
            return OpenAIAdapter(model_id=selected_model, api_key=settings.AI_API_KEY)
        logger.warning(
            "AI_API_KEY is not configured for OpenAI. Falling back to deterministic MockLLMAdapter."
        )
        return MockLLMAdapter(model_id=f"mock-{selected_model}")

    elif selected_provider == "gemini":
        if settings.AI_API_KEY:
            return GeminiAdapter(model_id=selected_model, api_key=settings.AI_API_KEY)
        logger.warning(
            "AI_API_KEY is not configured for Gemini. Falling back to deterministic MockLLMAdapter."
        )
        return MockLLMAdapter(model_id=f"mock-{selected_model}")

    elif selected_provider == "bedrock":
        return BedrockAdapter(model_id=selected_model, region_name=settings.AWS_REGION)

    elif selected_provider == "mock":
        return MockLLMAdapter(model_id=selected_model)

    else:
        logger.warning(
            f"Unknown AI_PROVIDER '{selected_provider}'. Using deterministic MockLLMAdapter."
        )
        return MockLLMAdapter(model_id=selected_model)

