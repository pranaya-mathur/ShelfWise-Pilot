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
    Factory resolving provider-neutral LLM adapter instance.

    Mock is used only when:
    - AI_PROVIDER=mock, or
    - credentials are missing AND settings.allow_ai_mock_fallback is True (local only).

    Staging/production fail loud instead of silently returning template copy.
    """
    selected_provider = (provider or settings.AI_PROVIDER).lower().strip()
    selected_model = model_id or settings.AI_MODEL_ID

    if selected_provider == "mock":
        if not settings.allow_ai_mock_fallback and settings.ENVIRONMENT != "local":
            raise RuntimeError(
                "AI_PROVIDER=mock is not allowed outside local development. "
                "Set AI_PROVIDER to openai|gemini|bedrock and configure AI_API_KEY."
            )
        return MockLLMAdapter(model_id=selected_model)

    if selected_provider == "openai":
        if settings.AI_API_KEY:
            return OpenAIAdapter(model_id=selected_model, api_key=settings.AI_API_KEY)
        if settings.allow_ai_mock_fallback:
            logger.warning(
                "AI_API_KEY is not configured for OpenAI. Using MockLLMAdapter (local mock fallback enabled)."
            )
            return MockLLMAdapter(model_id=f"mock-{selected_model}")
        raise RuntimeError(
            "AI_API_KEY is required for OpenAI. Silent mock fallback is disabled "
            f"(ENVIRONMENT={settings.ENVIRONMENT})."
        )

    if selected_provider == "gemini":
        if settings.AI_API_KEY:
            return GeminiAdapter(model_id=selected_model, api_key=settings.AI_API_KEY)
        if settings.allow_ai_mock_fallback:
            logger.warning(
                "AI_API_KEY is not configured for Gemini. Using MockLLMAdapter (local mock fallback enabled)."
            )
            return MockLLMAdapter(model_id=f"mock-{selected_model}")
        raise RuntimeError(
            "AI_API_KEY is required for Gemini. Silent mock fallback is disabled "
            f"(ENVIRONMENT={settings.ENVIRONMENT})."
        )

    if selected_provider == "bedrock":
        return BedrockAdapter(model_id=selected_model, region_name=settings.AWS_REGION)

    if settings.allow_ai_mock_fallback:
        logger.warning(
            f"Unknown AI_PROVIDER '{selected_provider}'. Using MockLLMAdapter (local mock fallback enabled)."
        )
        return MockLLMAdapter(model_id=selected_model)

    raise RuntimeError(
        f"Unknown AI_PROVIDER '{selected_provider}'. "
        "Use openai|gemini|bedrock|mock (mock only in local)."
    )
