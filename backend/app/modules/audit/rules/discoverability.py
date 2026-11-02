from typing import Any, Dict, Optional
from app.modules.audit.rules.base import (
    BaseRule,
    Dimension,
    EvaluationResult,
    RuleStatus,
    Severity,
)


class BrandInTitleRule(BaseRule):
    rule_id = "discoverability.brand_in_title"
    dimension = Dimension.DISCOVERABILITY
    severity = Severity.WARNING
    description = "Checks that verified brand name is explicitly mentioned in title for marketplace SEO and search indexing."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        brand = str(snapshot.get("brand") or "").strip()
        title = str(snapshot.get("title") or "").strip()

        if not brand:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=Severity.WARNING,
                field_path="brand",
                evidence="[brand attribute missing]",
                message="Brand attribute not specified; needed for search indexing and filter faceted navigation.",
                rule_version=self.version,
            )

        if brand.lower() not in title.lower():
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="title",
                evidence=f"Brand '{brand}' not found in title '{title}'",
                message=f"Brand '{brand}' missing from title: Adding brand name directly boosts marketplace search relevancy.",
                rule_version=self.version,
            )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="title",
            evidence=f"Brand '{brand}' present in title.",
            message="Brand is prominently placed in the title.",
            rule_version=self.version,
        )


class ModelInTitleRule(BaseRule):
    rule_id = "discoverability.model_in_title"
    dimension = Dimension.DISCOVERABILITY
    severity = Severity.INFO
    description = "Checks that model number or product line name is included in the title."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        model = str(snapshot.get("model") or (snapshot.get("attributes") or {}).get("model") or "").strip()
        title = str(snapshot.get("title") or "").strip()

        if not model:
            # If no model is defined in product specs, mark as not applicable or pass
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.PASS,
                severity=self.severity,
                field_path="model",
                evidence="No model specified in source record.",
                message="Model check passed (not specified in source).",
                rule_version=self.version,
            )

        if model.lower() not in title.lower():
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="title",
                evidence=f"Model '{model}' absent from title",
                message=f"Model '{model}' missing from title; shoppers searching by model will miss this SKU.",
                rule_version=self.version,
            )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="title",
            evidence=f"Model '{model}' present in title.",
            message="Model designation included in title.",
            rule_version=self.version,
        )


class CategoryTerminologyRule(BaseRule):
    rule_id = "discoverability.category_terminology"
    dimension = Dimension.DISCOVERABILITY
    severity = Severity.WARNING
    description = "Checks that the title contains relevant standard category nouns (e.g. 'Headphones', 'Earbuds', 'Shirt')."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        category = str(snapshot.get("category") or "").strip()
        title = str(snapshot.get("title") or "").lower()

        if not category:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="category",
                evidence="[category missing]",
                message="Category is missing; prevents accurate category taxonomy matching.",
                rule_version=self.version,
            )

        # Check if any significant word of the category is in the title
        category_words = [w.lower() for w in category.replace(">", "/").replace("/", " ").split() if len(w) > 3]
        matches = [w for w in category_words if w in title]

        if not matches:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="title",
                evidence=f"Category '{category}' terms not found in title",
                message=f"Include category keywords in title (e.g. '{category_words[0] if category_words else category}') to match searcher intent.",
                rule_version=self.version,
            )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="title",
            evidence=f"Found category terms: {', '.join(matches)}",
            message="Title contains category-relevant search terminology.",
            rule_version=self.version,
        )

