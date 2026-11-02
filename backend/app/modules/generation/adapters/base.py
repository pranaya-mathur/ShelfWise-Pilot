from abc import ABC, abstractmethod
from typing import Any, Dict, Tuple, Type
from pydantic import BaseModel, Field


class TokenUsage(BaseModel):
    """
    Standardized token consumption and latency metrics across all providers.
    """
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    duration_seconds: float = Field(default=0.0, ge=0.0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)


class LLMAdapter(ABC):
    """
    Provider-neutral LLM client abstraction per Blueprint Section 03 & 04.
    Decouples prompt building and validation logic from third-party vendor APIs.
    """

    def __init__(self, model_id: str):
        self.model_id = model_id

    @abstractmethod
    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[BaseModel],
        temperature: float = 0.2,
        max_tokens: int = 800,
    ) -> Tuple[Dict[str, Any], TokenUsage]:
        """
        Executes structured generation using JSON Schema enforcement.
        Returns the parsed dictionary conforming to response_schema and standardized TokenUsage.
        """
        pass

