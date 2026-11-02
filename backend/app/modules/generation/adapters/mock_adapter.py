import time
import re
from typing import Any, Dict, List, Tuple, Type
from pydantic import BaseModel
from app.modules.generation.adapters.base import LLMAdapter, TokenUsage
from app.modules.generation.adapters.pricing import calculate_token_cost


class MockLLMAdapter(LLMAdapter):
    """
    Deterministic production-grade mock adapter for testing and offline execution.
    Generates verified, grounded catalog patches without external network calls.
    """

    def __init__(self, model_id: str = "mock-grounded-model"):
        super().__init__(model_id=model_id)

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[BaseModel],
        temperature: float = 0.2,
        max_tokens: int = 800,
    ) -> Tuple[Dict[str, Any], TokenUsage]:
        start_time = time.perf_counter()

        # Extract product version ID from prompt
        version_id_match = re.search(r"PRODUCT VERSION ID:\s*([a-f0-9\-]+)", user_prompt, re.IGNORECASE)
        product_version_id = version_id_match.group(1) if version_id_match else "00000000-0000-0000-0000-000000000000"

        # Extract brand, model, material, category, dimensions
        brand_match = re.search(r"- Brand:\s*([^\n\r]+)", user_prompt)
        model_match = re.search(r"- Model:\s*([^\n\r]+)", user_prompt)
        material_match = re.search(r"- Material:\s*([^\n\r]+)", user_prompt)
        category_match = re.search(r"CATEGORY:\s*([^\n\r]+)", user_prompt)
        dimensions_match = re.search(r"- Size/Dimensions:\s*([^\n\r]+)", user_prompt)

        brand = brand_match.group(1).strip() if brand_match and brand_match.group(1).strip() != "None" else ""
        model = model_match.group(1).strip() if model_match and model_match.group(1).strip() != "None" else ""
        material = material_match.group(1).strip() if material_match and material_match.group(1).strip() != "None" else ""
        category = category_match.group(1).strip() if category_match and category_match.group(1).strip() != "None" else ""
        dimensions = dimensions_match.group(1).strip() if dimensions_match and dimensions_match.group(1).strip() != "None" else ""

        # Extract original title & description
        orig_title_match = re.search(r"ORIGINAL TITLE:\s*([^\n\r]+)", user_prompt)
        orig_title = orig_title_match.group(1).strip() if orig_title_match else ""

        # Check for edge case simulation tags in prompt (for automated testing)
        simulate_banned_term = "[SIMULATE_BANNED_TERM]" in user_prompt
        simulate_hallucination = "[SIMULATE_HALLUCINATION]" in user_prompt
        simulate_empty_proposals = "[SIMULATE_EMPTY]" in user_prompt

        proposals: List[Dict[str, Any]] = []
        supported_by: List[str] = []

        if simulate_empty_proposals:
            proposals = []
        elif simulate_banned_term:
            proposals.append({
                "field": "title",
                "proposed_text": f"100% cure guaranteed replica {brand} item",
                "supported_by": ["brand"] if brand else [],
                "rationale": "Simulated banned keyword violation for policy gate testing",
                "review_required": True,
            })
        elif simulate_hallucination:
            proposals.append({
                "field": "title",
                "proposed_text": f"{brand} Wireless Earbuds 120W SuperCharger 9999mAh Battery Waterproof",
                "supported_by": ["brand"] if brand else [],
                "rationale": "Simulated ungrounded technical specifications for hallucination gate testing",
                "review_required": True,
            })
        else:
            # Build grounded title proposal
            title_parts = []
            if brand:
                title_parts.append(brand)
                supported_by.append("brand")
            if model:
                title_parts.append(model)
                supported_by.append("model")
            if category:
                title_parts.append(category)
                supported_by.append("category")
            elif orig_title:
                clean_orig = re.sub(r"[!@#$%^&*()_+={}\[\]:;\"'<>?,/]+", " ", orig_title).strip()
                title_parts.append(clean_orig)
            if material:
                title_parts.append(f"({material})")
                supported_by.append("material")

            proposed_title = " - ".join(part for part in title_parts if part) or "Optimized Product Listing"
            if len(proposed_title) < 20 and orig_title:
                proposed_title = f"{proposed_title} - Premium Quality"

            proposals.append({
                "field": "title",
                "proposed_text": proposed_title[:150],
                "supported_by": supported_by.copy(),
                "rationale": "Reconstructed title ensuring verified brand and model discoverability with standardized casing",
                "review_required": True,
            })

            # Build grounded description proposal
            desc_points = []
            if brand:
                desc_points.append(f"Crafted by verified manufacturer {brand}.")
            if model:
                desc_points.append(f"Official model reference: {model}.")
            if material:
                desc_points.append(f"Manufactured from high-grade {material}.")
            if dimensions:
                desc_points.append(f"Standard dimensions: {dimensions}.")
                supported_by.append("dimensions")

            desc_body = " ".join(desc_points) or "Comprehensive catalog listing verified against source supplier documentation."
            proposals.append({
                "field": "description",
                "proposed_text": desc_body,
                "supported_by": list(set(supported_by)),
                "rationale": "Structured professional product overview strictly grounded in verified supplier attributes",
                "review_required": True,
            })

        duration = max(round(time.perf_counter() - start_time, 4), 0.001)
        prompt_tokens = len(user_prompt.split()) + 40
        completion_tokens = 90
        total_tokens = prompt_tokens + completion_tokens
        cost = calculate_token_cost(self.model_id, prompt_tokens, completion_tokens)

        usage = TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            duration_seconds=duration,
            estimated_cost_usd=cost,
        )

        output_dict = {
            "product_version_id": product_version_id,
            "proposals": proposals,
            "warnings": [] if proposals else ["Insufficient verified attributes to synthesize improvements without guessing"],
        }

        return output_dict, usage

