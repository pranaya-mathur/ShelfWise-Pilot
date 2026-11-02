import json
import time
from typing import Any, Dict, Optional, Tuple, Type
from pydantic import BaseModel
from app.modules.generation.adapters.base import LLMAdapter, TokenUsage
from app.modules.generation.adapters.pricing import calculate_token_cost


class BedrockAdapter(LLMAdapter):
    """
    AWS Bedrock Converse API adapter per Blueprint Section 03 & 04.
    """

    def __init__(
        self,
        model_id: str = "anthropic.claude-3-5-sonnet-20240620-v1:0",
        region_name: str = "us-east-1",
    ):
        super().__init__(model_id=model_id)
        self.region_name = region_name

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[BaseModel],
        temperature: float = 0.2,
        max_tokens: int = 800,
    ) -> Tuple[Dict[str, Any], TokenUsage]:
        try:
            import boto3
        except ImportError:
            raise RuntimeError("The 'boto3' package is not installed.")

        client = boto3.client("bedrock-runtime", region_name=self.region_name)
        start_time = time.perf_counter()

        response = client.converse(
            modelId=self.model_id,
            messages=[{"role": "user", "content": [{"text": user_prompt}]}],
            system=[{"text": system_prompt}],
            inferenceConfig={
                "temperature": temperature,
                "maxTokens": max_tokens,
            },
        )

        duration = max(round(time.perf_counter() - start_time, 4), 0.001)

        output_message = response.get("output", {}).get("message", {})
        text_content = ""
        for block in output_message.get("content", []):
            if "text" in block:
                text_content += block["text"]

        parsed_data = json.loads(text_content or "{}")

        metrics = response.get("usage", {})
        prompt_tokens = metrics.get("inputTokens", 0)
        completion_tokens = metrics.get("outputTokens", 0)
        total_tokens = metrics.get("totalTokens", prompt_tokens + completion_tokens)
        cost = calculate_token_cost(self.model_id, prompt_tokens, completion_tokens)

        usage = TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            duration_seconds=duration,
            estimated_cost_usd=cost,
        )

        return parsed_data, usage

