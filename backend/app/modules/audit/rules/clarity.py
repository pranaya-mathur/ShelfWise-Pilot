import re
from typing import Any, Dict, Optional
from app.modules.audit.rules.base import (
    BaseRule,
    Dimension,
    EvaluationResult,
    RuleStatus,
    Severity,
)

VAGUE_PHRASES = [
    "great sound",
    "best quality",
    "top quality",
    "super quality",
    "high quality",
    "100% best",
    "amazing product",
    "very good",
    "awesome product",
    "number one quality",
    "the best",
]


class TitleLengthThresholdRule(BaseRule):
    rule_id = "clarity.title_length_threshold"
    dimension = Dimension.CONTENT_CLARITY
    severity = Severity.WARNING
    description = "Checks title length against marketplace sweet-spot (20 to 150 characters)."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        title = str(snapshot.get("title") or "").strip()
        length = len(title)

        if length < 20:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=Severity.WARNING,
                field_path="title",
                evidence=f"'{title}' (Length: {length} chars)",
                message="Title is too generic: add verified color, model and connectivity details.",
                rule_version=self.version,
            )

        if length > 150:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=Severity.INFO,
                field_path="title",
                evidence=f"Length: {length} chars (exceeds 150 limit)",
                message="Title exceeds recommended 150 characters and will truncate on mobile search SERPs.",
                rule_version=self.version,
            )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="title",
            evidence=f"Length: {length} chars",
            message="Title length is well-balanced for mobile and desktop display.",
            rule_version=self.version,
        )


class VagueWordingRule(BaseRule):
    rule_id = "clarity.vague_wording"
    dimension = Dimension.CONTENT_CLARITY
    severity = Severity.WARNING
    description = "Detects generic fluff language and vague subjective claims (e.g., 'Great sound. Best quality.')."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        corpus = f"{snapshot.get('title', '')} {snapshot.get('description', '')}".lower()

        found_phrases = [p for p in VAGUE_PHRASES if p in corpus]
        if found_phrases:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="description",
                evidence=f"Detected vague phrasing: '{', '.join(found_phrases)}'",
                message="Generic language; draft benefit-led copy from verified facts.",
                rule_version=self.version,
            )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="description",
            evidence="No generic fluff phrases found.",
            message="Content uses concrete, informative phrasing.",
            rule_version=self.version,
        )


class RepetitionStuffingRule(BaseRule):
    rule_id = "clarity.repetition_keyword_stuffing"
    dimension = Dimension.CONTENT_CLARITY
    severity = Severity.WARNING
    description = "Detects repetitive keyword stuffing in product description."

    def evaluate(self, snapshot: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> EvaluationResult:
        desc = str(snapshot.get("description") or "").lower()
        words = re.findall(r"\b[a-z]{4,}\b", desc)

        if not words or len(words) < 10:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.PASS,
                severity=self.severity,
                field_path="description",
                evidence="Word count within bounds.",
                message="No repetition detected.",
                rule_version=self.version,
            )

        word_counts = {}
        for w in words:
            word_counts[w] = word_counts.get(w, 0) + 1

        stuffed_words = [w for w, c in word_counts.items() if c >= 5 and c / len(words) > 0.12]
        if stuffed_words:
            return EvaluationResult(
                rule_id=self.rule_id,
                dimension=self.dimension,
                status=RuleStatus.FAIL,
                severity=self.severity,
                field_path="description",
                evidence=f"Repeated words: {', '.join(stuffed_words)}",
                message="Keyword stuffing detected: excessive repetition of the same keywords reduces readability.",
                rule_version=self.version,
            )

        return EvaluationResult(
            rule_id=self.rule_id,
            dimension=self.dimension,
            status=RuleStatus.PASS,
            severity=self.severity,
            field_path="description",
            evidence="Word frequency distribution normal.",
            message="No keyword stuffing detected.",
            rule_version=self.version,
        )

