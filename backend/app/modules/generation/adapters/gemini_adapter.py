import json
import time
from typing import Any, Dict, Optional, Tuple, Type
from pydantic import BaseModel
from app.modules.generation.adapters.base import LLMAdapter, TokenUsage
from app.modules.generation.adapters.pricing import calculate_token_cost


class GeminiAdapter(LLMAdapter):
    """
    Google Gemini Structured Outputs adapter per Blueprint Section 03 & 04.
    """

    def __init__(self, model_id: str = "gemini-1.5-flash", api_key: Optional[str] = None):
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
                "Gemini API key is missing. Configure AI_API_KEY or GEMINI_API_KEY environment variable."
            )

        try:
            import google.generativeai as genai
        except ImportError:
            raise RuntimeError("The 'google-generativeai' package is not installed.")

        genai.configure(api_key=self.api_key)
        start_time = time.perf_counter()

        model = genai.GenerativeModel(
            model_name=self.model_id,
            system_instruction=system_prompt,
            generation_config=genai.GenerationConfig(
                response_mime_type="application/json",
                temperature=temperature,
                max_output_tokens=max_tokens,
            ),
        )

        response = await model.generate_content_async(user_prompt)
        duration = max(round(time.perf_counter() - start_time, 4), 0.001)

        raw_text = response.text or "{}"
        parsed_data = json.loads(raw_text)

        # Token counts from usage_metadata if available
        prompt_tokens = 0
        completion_tokens = 0
        if hasattr(response, "usage_metadata") and response.usage_metadata:
            prompt_tokens = getattr(response.usage_metadata, "prompt_token_count", 0)
            completion_tokens = getattr(response.usage_metadata, "candidates_token_count", 0)

        total_tokens = prompt_tokens + completion_tokens
        cost = calculate_token_cost(self.model_id, prompt_tokens, completion_tokens)

        usage = TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            duration_seconds=duration,
            estimated_cost_usd=cost,
        )

        return parsed_data, usage

