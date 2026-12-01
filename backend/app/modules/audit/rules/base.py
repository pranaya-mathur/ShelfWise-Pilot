from abc import ABC, abstractmethod
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class Dimension(str, Enum):
    """
    The 5 standard catalog diagnostic quality dimensions from Blueprint Section 06.
    """
    COMPLETENESS = "completeness"
    ACCURACY_AND_CONSISTENCY = "accuracy_and_consistency"
    CONTENT_CLARITY = "content_clarity"
    DISCOVERABILITY = "discoverability"
    POLICY_AND_CLAIMS = "policy_and_claims"


# Blueprint Section 06 baseline dimension weights (Sum = 1.0)
DIMENSION_WEIGHTS: Dict[Dimension, float] = {
    Dimension.COMPLETENESS: 0.35,
    Dimension.ACCURACY_AND_CONSISTENCY: 0.25,
    Dimension.CONTENT_CLARITY: 0.20,
    Dimension.DISCOVERABILITY: 0.15,
    Dimension.POLICY_AND_CLAIMS: 0.05,
}


class Severity(str, Enum):
    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    INFO = "INFO"


class RuleStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    # v2: the rule applies but the inputs it needs were not captured. Never counted as PASS or FAIL.
    NOT_EVALUATED = "NOT_EVALUATED"


class EvaluationResult(BaseModel):
    """
    Immutable rule evaluation output per Blueprint Section 06.
    Zero hallucination, 100% reproducible.
    """
    rule_id: str
    dimension: Dimension
    status: RuleStatus
    severity: Severity
    field_path: str
    evidence: str
    message: str
    rule_version: str = "v1.0.0"
    # v2-only metadata (None/[] for v1 results so v1 output stays byte-identical in meaning)
    area: Optional[str] = None
    pack: Optional[str] = None
    missing_inputs: List[str] = Field(default_factory=list)


class BaseRule(ABC):
    """
    Declarative specification interface for deterministic audit rules.
    """
    rule_id: str
    dimension: Dimension
    severity: Severity
    version: str = "v1.0.0"
    description: str
    category_applicability: Optional[List[str]] = None  # None means applies to all categories

    def is_applicable(self, category: Optional[str]) -> bool:
        if not self.category_applicability:
            return True
        if not category:
            return False
        category_lower = category.lower().strip()
        return any(app_cat.lower() in category_lower for app_cat in self.category_applicability)

    @abstractmethod
    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        """
        Evaluate product snapshot attributes.
        Returns EvaluationResult with status (PASS / FAIL / NOT_APPLICABLE).
        """
        pass

