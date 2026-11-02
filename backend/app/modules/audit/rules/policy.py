import re
from typing import Any, Dict, Optional
from app.modules.audit.rules.base import (
    BaseRule,
    Dimension,
    EvaluationResult,
    RuleStatus,
    Severity,
)

BANNED_KEYWORDS = [
    "replica",
    "counterfeit",
    "fake",
    "knockoff",
    "fda approved",
    "miracle cure",
    "covid cure",
    "illegal",
]

UNSUPPORTED_CLAIMS = [
    "100% cure",
    "permanent fix",
    "cure all",
    "miracle result",
    "guaranteed forever",
    "100% guaranteed weight loss",
    "permanent pain relief",
]


class BannedKeywordsRule(BaseRule):
    rule_id = "policy.banned_keywords"
    dimension = Dimension.POLICY_AND_CLAIMS
    severity = Severity.CRITICAL
    description = "Checks that product content does not contain prohibited marketplace blacklist terms."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        corpus = f"{snapshot.get('title', '')} {snapshot.get('description', '')}".lower()

        found = [kw for kw in BANNED_KEYWORDS if re.search(r"\b" + re.escape(kw) + r"\b", corpus)]
        if found:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="description",
                evidence=f"Prohibited keywords found: {', '.join(found)}",
                message=f"Banned keyword detected ('{found[0]}'): violates platform listing policies and risks catalog suspension.",
                rule_version=self.version,
            )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="description",
            evidence="No prohibited terms found.",
            message="Content complies with marketplace keyword policies.",
            rule_version=self.version,
        )


class UnsupportedClaimsRule(BaseRule):
    rule_id = "policy.unsupported_claims"
    dimension = Dimension.POLICY_AND_CLAIMS
    severity = Severity.CRITICAL
    description = "Detects unsupported absolute marketing claims and illegal guarantees."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        corpus = f"{snapshot.get('title', '')} {snapshot.get('description', '')}".lower()

        found = [claim for claim in UNSUPPORTED_CLAIMS if claim in corpus]
        if found:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="description",
                evidence=f"Unsupported absolute claim: '{found[0]}'",
                message=f"Unsupported claim detected ('{found[0]}'): Absolute performance guarantees violate consumer protection policies.",
                rule_version=self.version,
            )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="description",
            evidence="No unsupported claims detected.",
            message="Claims are grounded and adhere to advertising guidelines.",
            rule_version=self.version,
        )

