from typing import Any, Dict, Optional
from app.modules.audit.rules.base import (
    BaseRule,
    Dimension,
    EvaluationResult,
    RuleStatus,
    Severity,
)


class TitlePresentRule(BaseRule):
    rule_id = "completeness.title_present"
    dimension = Dimension.COMPLETENESS
    severity = Severity.CRITICAL
    description = "Checks that product title is present and has at least 5 characters."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        title = str(snapshot.get("title") or "").strip()
        if not title:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="title",
                evidence="[empty or missing]",
                message="Critical attribute missing: Product title is required.",
                rule_version=self.version,
            )
        if len(title) < 5:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="title",
                evidence=f"'{title}' (length: {len(title)})",
                message="Title is too short to be descriptive (minimum 5 characters).",
                rule_version=self.version,
            )
        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="title",
            evidence=f"'{title[:40]}...'",
            message="Title is present and valid.",
            rule_version=self.version,
        )


class DescriptionPresentRule(BaseRule):
    rule_id = "completeness.description_present"
    dimension = Dimension.COMPLETENESS
    severity = Severity.CRITICAL
    description = "Checks that product description is present and not empty."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        desc = str(snapshot.get("description") or "").strip()
        if not desc:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="description",
                evidence="[empty or missing]",
                message="Critical attribute missing: Product description is required for conversion.",
                rule_version=self.version,
            )
        if len(desc) < 15:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=Severity.WARNING,
                field_path="description",
                evidence=f"'{desc}' (length: {len(desc)})",
                message="Product description is thin; customer needs detailed product specs.",
                rule_version=self.version,
            )
        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="description",
            evidence=f"'{desc[:40]}...'",
            message="Description is present and adequate.",
            rule_version=self.version,
        )


class CategoryCriticalAttributesRule(BaseRule):
    rule_id = "completeness.category_critical_attributes"
    dimension = Dimension.COMPLETENESS
    severity = Severity.CRITICAL
    description = "Evaluates category-mandatory technical specifications (e.g. battery life, connectivity for electronics; material, size for apparel)."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        category = str(snapshot.get("category") or "").lower()
        attributes = snapshot.get("attributes") or {}

        # Merge top-level attributes with nested dict
        combined = {**snapshot, **attributes}

        # 1. Electronics / Audio Category
        if any(kw in category for kw in ["electronic", "audio", "headphone", "earbud", "gadget", "wireless"]):
            required = ["battery_life", "connectivity"]
            missing = [k for k in required if not combined.get(k)]
            if missing:
                return EvaluationResult(
                    rule_id=self.rule_id,
                    dimension=self.dimension,
                    status=RuleStatus.FAIL,
                    severity=Severity.CRITICAL,
                    field_path=f"attributes.{missing[0]}",
                    evidence=f"Missing mandatory specifications: {', '.join(missing)}",
                    message="Critical attribute missing; request supplier-verified technical data.",
                    rule_version=self.version,
                )

        # 2. Apparel / Clothing Category
        elif any(kw in category for kw in ["apparel", "clothing", "wear", "shirt", "pant", "shoe", "dress"]):
            required = ["material", "size"]
            missing = [k for k in required if not combined.get(k)]
            if missing:
                return EvaluationResult(
                    rule_id=self.rule_id,
                    dimension=self.dimension,
                    status=RuleStatus.FAIL,
                    severity=Severity.CRITICAL,
                    field_path=f"attributes.{missing[0]}",
                    evidence=f"Missing apparel attributes: {', '.join(missing)}",
                    message="Size and fabric material are required for apparel listings.",
                    rule_version=self.version,
                )

        # 3. General Fallback
        else:
            if not attributes and not snapshot.get("brand"):
                return EvaluationResult(
                    rule_id=self.rule_id,
                    dimension=self.dimension,
                    status=RuleStatus.FAIL,
                    severity=Severity.WARNING,
                    field_path="attributes",
                    evidence="[no structured specifications provided]",
                    message="Listing lacks structured specifications and brand data.",
                    rule_version=self.version,
                )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="attributes",
            evidence="Category attributes satisfied.",
            message="Required category specifications are populated.",
            rule_version=self.version,
        )


class IdentifierValidRule(BaseRule):
    rule_id = "completeness.identifier_valid"
    dimension = Dimension.COMPLETENESS
    severity = Severity.CRITICAL
    description = "Checks that product has a valid SKU or primary barcode identifier."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        sku = str(snapshot.get("sku") or "").strip()
        barcode = str(snapshot.get("barcode") or snapshot.get("upc") or snapshot.get("gtin") or "").strip()

        if not sku and not barcode:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="sku",
                evidence="[missing SKU and barcode]",
                message="Critical identifier missing: Product must have a valid SKU or barcode identifier.",
                rule_version=self.version,
            )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="sku",
            evidence=f"SKU: '{sku or barcode}'",
            message="Identifier is present and valid.",
            rule_version=self.version,
        )


class ImageLinksRule(BaseRule):
    rule_id = "completeness.image_links_present"
    dimension = Dimension.COMPLETENESS
    severity = Severity.WARNING
    description = "Checks that at least one product image link is provided."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        image_url = snapshot.get("image_url") or snapshot.get("images") or snapshot.get("image")
        if not image_url:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="image_url",
                evidence="[no image URL provided]",
                message="Product image is missing; image links are required for marketplace publishing.",
                rule_version=self.version,
            )
        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="image_url",
            evidence=f"'{str(image_url)[:40]}...'",
            message="Product image URL is present.",
            rule_version=self.version,
        )

