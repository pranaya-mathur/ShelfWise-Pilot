from typing import Dict, Tuple

# Pricing per 1,000,000 tokens (USD): (prompt_cost_per_m, completion_cost_per_m)
MODEL_PRICING_PER_MILLION: Dict[str, Tuple[float, float]] = {
    # OpenAI
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4-turbo": (10.00, 30.00),
    "gpt-3.5-turbo": (0.50, 1.50),
    # Google Gemini
    "gemini-1.5-flash": (0.075, 0.30),
    "gemini-1.5-pro": (1.25, 5.00),
    "gemini-2.0-flash": (0.10, 0.40),
    # AWS Bedrock / Anthropic Claude
    "anthropic.claude-3-5-sonnet-20240620-v1:0": (3.00, 15.00),
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-3-haiku": (0.25, 1.25),
    # Mock / Fallback
    "mock": (0.0, 0.0),
    "mock-grounded-model": (0.0, 0.0),
}


def calculate_token_cost(
    model_id: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    """
    Calculates the approximate USD cost for token usage according to provider rates.
    """
    # Normalize model ID
    normalized_id = model_id.lower().strip()
    rate = MODEL_PRICING_PER_MILLION.get(normalized_id)
    if not rate:
        # Match by prefix (e.g. gpt-4o-mini-2024-07-18 -> gpt-4o-mini)
        for key, val in MODEL_PRICING_PER_MILLION.items():
            if key in normalized_id:
                rate = val
                break
        if not rate:
            rate = (0.20, 0.80)  # Conservative enterprise average

    prompt_cost = (prompt_tokens / 1_000_000.0) * rate[0]
    completion_cost = (completion_tokens / 1_000_000.0) * rate[1]
    return round(prompt_cost + completion_cost, 6)

