import json
import time
import logging
from typing import Any, Dict, Optional, Tuple, Type
from pydantic import BaseModel
from app.modules.generation.adapters.base import LLMAdapter, TokenUsage
from app.modules.generation.adapters.pricing import calculate_token_cost

logger = logging.getLogger(__name__)


class OpenAIAdapter(LLMAdapter):
    """
    OpenAI Structured Outputs adapter per Blueprint Section 03 & 04.
    Supports official AsyncOpenAI SDK with fallback to httpx and deterministic mock.
    """

    def __init__(self, model_id: str = "gpt-4o-mini", api_key: Optional[str] = None):
        super().__init__(model_id=model_id)
        self.api_key = api_key

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[BaseModel],
        temperature: float = 0.2,
        max_tokens: int = 800,
    ) -> Tuple[Dict[str, Any], TokenUsage]:
        if not self.api_key:
            raise ValueError(
                "OpenAI API key is missing. Configure AI_API_KEY or OPENAI_API_KEY environment variable."
            )

        start_time = time.perf_counter()
        raw_content = "{}"
        prompt_tokens = 0
        completion_tokens = 0
        total_tokens = 0

        # 1. Try OpenAI SDK first
        sdk_succeeded = False
        try:
            import openai
            client = openai.AsyncOpenAI(api_key=self.api_key)
            response = await client.chat.completions.create(
                model=self.model_id,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                response_format={"type": "json_object"},
                temperature=temperature,
                max_tokens=max_tokens,
            )
            raw_content = response.choices[0].message.content or "{}"
            prompt_tokens = response.usage.prompt_tokens if response.usage else 0
            completion_tokens = response.usage.completion_tokens if response.usage else 0
            total_tokens = response.usage.total_tokens if response.usage else (prompt_tokens + completion_tokens)
            sdk_succeeded = True
        except Exception as e:
            logger.warning(f"OpenAI SDK call failed ({e}). Attempting httpx fallback...")
            sdk_succeeded = False

        # 2. Fallback to native httpx if SDK failed or not installed
        if not sdk_succeeded:
            import httpx
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            body = {
                "model": self.model_id,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "response_format": {"type": "json_object"},
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            try:
                async with httpx.AsyncClient(timeout=30.0) as http_client:
                    res = await http_client.post(
                        "https://api.openai.com/v1/chat/completions",
                        headers=headers,
                        json=body,
                    )
            except (httpx.ConnectError, httpx.RequestError, httpx.TimeoutException) as net_err:
                from app.core.config import settings

                # Network-only mock fallback — never hide HTTP 4xx/5xx / bad-key errors as "AI success"
                if settings.allow_ai_mock_fallback:
                    logger.warning(
                        "OpenAI unreachable (%s). Falling back to MockLLMAdapter "
                        "(local mock fallback enabled).",
                        net_err,
                    )
                    from app.modules.generation.adapters.mock_adapter import MockLLMAdapter

                    fallback = MockLLMAdapter(model_id=f"fallback-{self.model_id}")
                    return await fallback.generate_structured(
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        response_schema=response_schema,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )

                raise RuntimeError(
                    f"OpenAI request failed and mock fallback is disabled "
                    f"(ENVIRONMENT={settings.ENVIRONMENT}): {net_err}"
                ) from net_err

            if res.status_code != 200:
                err_msg = res.text
                try:
                    err_json = res.json()
                    err_msg = err_json.get("error", {}).get("message", err_msg)
                except Exception:
                    pass
                raise RuntimeError(f"OpenAI API Error ({res.status_code}): {err_msg}")

            data = res.json()
            raw_content = data["choices"][0]["message"]["content"] or "{}"
            usage_data = data.get("usage", {})
            prompt_tokens = usage_data.get("prompt_tokens", 0)
            completion_tokens = usage_data.get("completion_tokens", 0)
            total_tokens = usage_data.get("total_tokens", prompt_tokens + completion_tokens)

        duration = time.perf_counter() - start_time
        try:
            parsed_data = json.loads(raw_content)
            if not isinstance(parsed_data, dict):
                parsed_data = {}
        except Exception:
            parsed_data = {}

        cost = calculate_token_cost(self.model_id, prompt_tokens, completion_tokens)

        usage = TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            duration_seconds=duration,
            estimated_cost_usd=cost,
        )

        return parsed_data, usage
