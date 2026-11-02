from typing import Dict, List, Optional
from app.modules.audit.rules.base import BaseRule, Dimension
from app.modules.audit.rules.completeness import (
    TitlePresentRule,
    DescriptionPresentRule,
    CategoryCriticalAttributesRule,
    IdentifierValidRule,
    ImageLinksRule,
)
from app.modules.audit.rules.accuracy import (
    MalformedUnitsRule,
    ConflictingDimensionsRule,
    SkuFormatRule,
)
from app.modules.audit.rules.clarity import (
    TitleLengthThresholdRule,
    VagueWordingRule,
    RepetitionStuffingRule,
)
from app.modules.audit.rules.discoverability import (
    BrandInTitleRule,
    ModelInTitleRule,
    CategoryTerminologyRule,
)
from app.modules.audit.rules.policy import (
    BannedKeywordsRule,
    UnsupportedClaimsRule,
)


class RuleRegistry:
    """
    Central declarative registry for deterministic catalog diagnostic rules.
    """
    RULE_SET_VERSION = "v1.0.0"

    def __init__(self):
        self._rules: Dict[str, BaseRule] = {}
        self._register_default_rules()

    def _register_default_rules(self):
        default_rules: List[BaseRule] = [
            # 1. Completeness (Weight: 35)
            TitlePresentRule(),
            DescriptionPresentRule(),
            CategoryCriticalAttributesRule(),
            IdentifierValidRule(),
            ImageLinksRule(),

            # 2. Accuracy & Consistency (Weight: 25)
            MalformedUnitsRule(),
            ConflictingDimensionsRule(),
            SkuFormatRule(),

            # 3. Content Clarity (Weight: 20)
            TitleLengthThresholdRule(),
            VagueWordingRule(),
            RepetitionStuffingRule(),

            # 4. Discoverability (Weight: 15)
            BrandInTitleRule(),
            ModelInTitleRule(),
            CategoryTerminologyRule(),

            # 5. Policy & Claims (Weight: 5)
            BannedKeywordsRule(),
            UnsupportedClaimsRule(),
        ]
        for rule in default_rules:
            self._rules[rule.rule_id] = rule

    def get_rule(self, rule_id: str) -> Optional[BaseRule]:
        return self._rules.get(rule_id)

    def get_all_rules(self) -> List[BaseRule]:
        return list(self._rules.values())

    def get_rules_for_dimension(self, dimension: Dimension) -> List[BaseRule]:
        return [r for r in self._rules.values() if r.dimension == dimension]


# Global singleton registry
rule_registry = RuleRegistry()

