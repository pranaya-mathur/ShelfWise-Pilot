import re
from typing import Any, Dict, Optional
from app.modules.audit.rules.base import (
    BaseRule,
    Dimension,
    EvaluationResult,
    RuleStatus,
    Severity,
)

# Regex to detect unit attached directly to number without space (e.g., 12cm, 500mah, 2.4ghz, 15kg)
MALFORMED_UNIT_REGEX = re.compile(
    r"\b(\d+(?:[\.,]\d+)?)(cm|mm|m|inch|inches|kg|g|mg|mah|ghz|mhz|v|w|hz)\b",
    re.IGNORECASE,
)


class MalformedUnitsRule(BaseRule):
    rule_id = "accuracy.malformed_units"
    dimension = Dimension.ACCURACY_AND_CONSISTENCY
    severity = Severity.WARNING
    description = "Detects malformed measurement units lacking whitespace between magnitude and metric (e.g. '12cm' vs '12 cm')."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        text_corpus = f"{snapshot.get('title', '')} {snapshot.get('description', '')}"
        matches = MALFORMED_UNIT_REGEX.findall(text_corpus)

        if matches:
            first_val, first_unit = matches[0]
            malformed_sample = f"{first_val}{first_unit}"
            correct_sample = f"{first_val} {first_unit}"
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="description",
                evidence=f"Found: '{malformed_sample}'",
                message=f"Malformed measurement unit: Missing space between number and unit (use '{correct_sample}').",
                rule_version=self.version,
            )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="description",
            evidence="No malformed units detected.",
            message="Measurement units adhere to standard typographic spacing.",
            rule_version=self.version,
        )


class ConflictingDimensionsRule(BaseRule):
    rule_id = "accuracy.conflicting_dimensions"
    dimension = Dimension.ACCURACY_AND_CONSISTENCY
    severity = Severity.WARNING
    description = "Checks that product dimensions (length, width, height) are structured and consistent."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        dims = snapshot.get("dimensions") or (snapshot.get("attributes") or {}).get("dimensions")
        if dims and isinstance(dims, str):
            # Check for non-standard dimension notation like "10x20" without unit
            if re.match(r"^\d+\s*x\s*\d+(\s*x\s*\d+)?$", dims.strip(), re.IGNORECASE):
                return EvaluationResult(
                    rule_id=self.rule_id,
                    dimension=self.dimension,
                    status=RuleStatus.FAIL,
                    severity=self.severity,
                    field_path="attributes.dimensions",
                    evidence=f"'{dims}'",
                    message="Dimensions lack unit specification (e.g., specify '10 x 20 x 5 cm').",
                    rule_version=self.version,
                )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="attributes.dimensions",
            evidence="Dimensions notation valid.",
            message="Dimensions format is consistent.",
            rule_version=self.version,
        )


class SkuFormatRule(BaseRule):
    rule_id = "accuracy.sku_format"
    dimension = Dimension.ACCURACY_AND_CONSISTENCY
    severity = Severity.WARNING
    description = "Checks that SKU identifier follows clean alphanumeric format without control characters or trailing whitespace."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        raw_sku = str(snapshot.get("sku") or "")
        if not raw_sku:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.PASS,  # Completeness rule handles empty SKU
                severity=self.severity,
                field_path="sku",
                evidence="N/A",
                message="SKU handled by completeness check.",
                rule_version=self.version,
            )

        if raw_sku != raw_sku.strip():
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="sku",
                evidence=f"'{raw_sku}'",
                message="SKU contains leading or trailing whitespace.",
                rule_version=self.version,
            )

        if re.search(r"[^\w\-\.\/]", raw_sku):
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="sku",
                evidence=f"'{raw_sku}'",
                message="SKU contains non-standard punctuation or control characters.",
                rule_version=self.version,
            )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="sku",
            evidence=f"'{raw_sku}'",
            message="SKU format is clean and canonical.",
            rule_version=self.version,
        )

