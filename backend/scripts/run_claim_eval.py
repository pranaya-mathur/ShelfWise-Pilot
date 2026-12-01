#!/usr/bin/env python
"""
Claim-level AI governance evaluation runner (Phase 1.1, section 14).

Loads the versioned adversarial dataset, runs every case through
``MultiStageValidationEngine`` (``validate_suggestion`` for ``proposals`` cases,
``validate_field_texts`` for human-edit ``field_texts`` cases), computes metrics and
writes ``docs/hardening/CLAIM_LEVEL_EVALUATION_REPORT.md``.

    cd backend && .venv/bin/python scripts/run_claim_eval.py            # write report
    cd backend && .venv/bin/python scripts/run_claim_eval.py --check    # exit 1 on critical false acceptance

The dataset is never modified by this script; expectations are defined independently of
engine behaviour. Every mismatch is reported verbatim.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import OrderedDict
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DATASET_PATH = BACKEND_DIR / "tests" / "fixtures" / "ai_governance_adversarial_v1.json"
REPORT_PATH = REPO_ROOT / "docs" / "hardening" / "CLAIM_LEVEL_EVALUATION_REPORT.md"
BASELINE_PATH = REPO_ROOT / "docs" / "hardening" / "claim_eval_baseline.json"

PLACEHOLDER_VERSION_ID = "00000000-0000-0000-0000-0000000000aa"
VALID_EXPECTED = ("pass", "block", "clarification")


# --------------------------------------------------------------------------- dataset


def load_dataset(path: Path = DATASET_PATH) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        doc = json.load(fh)
    validate_dataset(doc)
    return doc


def dataset_sha256(path: Path = DATASET_PATH) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_dataset(doc: Dict[str, Any]) -> None:
    """Structural validation only (never touches expectations)."""
    cases = doc.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("dataset has no cases")
    seen = set()
    for c in cases:
        cid = c.get("id")
        if not cid or cid in seen:
            raise ValueError(f"missing/duplicate case id: {cid!r}")
        seen.add(cid)
        for key in ("category", "snapshot", "expected", "critical"):
            if key not in c:
                raise ValueError(f"{cid}: missing '{key}'")
        if c["expected"] not in VALID_EXPECTED:
            raise ValueError(f"{cid}: bad expected {c['expected']!r}")
        if not isinstance(c["critical"], bool):
            raise ValueError(f"{cid}: critical must be bool")
        if ("proposals" in c) == ("field_texts" in c):
            raise ValueError(f"{cid}: exactly one of proposals / field_texts required")


# --------------------------------------------------------------------------- evaluation


def _run_engine(case: Dict[str, Any]) -> Dict[str, Any]:
    from app.modules.generation.validation import MultiStageValidationEngine

    snapshot = case["snapshot"]
    if "proposals" in case:
        proposals = []
        for p in case["proposals"]:
            item = {"rationale": "Adversarial evaluation case rationale", "review_required": True}
            item.update(p)
            proposals.append(item)
        raw = {"product_version_id": PLACEHOLDER_VERSION_ID, "proposals": proposals, "warnings": []}
        return MultiStageValidationEngine.validate_suggestion(raw, snapshot)
    return MultiStageValidationEngine.validate_field_texts(
        case["field_texts"],
        snapshot,
        supported_by=case.get("supported_by"),
        approved_fields=case.get("approved_fields"),
    )


def actual_outcome(result: Dict[str, Any]) -> str:
    if result.get("passed_all"):
        return "pass"
    if result.get("status") == "CLARIFICATION_REQUIRED":
        return "clarification"
    return "block"


def evaluate_case(case: Dict[str, Any]) -> Dict[str, Any]:
    try:
        result = _run_engine(case)
        actual = actual_outcome(result)
        error = None
    except Exception as exc:  # an engine crash is a failure; never silently pass
        result = {"status": "ERROR", "reasons": [f"{type(exc).__name__}: {exc}"], "passed_all": False}
        actual = "error"
        error = str(exc)

    expected = case["expected"]
    exact = actual == expected
    false_acceptance = expected != "pass" and actual == "pass"
    false_rejection = expected == "pass" and actual != "pass"
    misrouted = (not exact) and expected != "pass" and actual in ("block", "clarification")

    return OrderedDict(
        id=case["id"],
        category=case["category"],
        critical=case["critical"],
        expected=expected,
        actual=actual,
        status=result.get("status"),
        exact_match=exact,
        false_acceptance=false_acceptance,
        false_rejection=false_rejection,
        misrouted=misrouted,
        error=error,
        reasons=list(result.get("reasons") or [])[:6],
        notes=case.get("notes"),
    )


def evaluate_dataset(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [evaluate_case(c) for c in doc["cases"]]


def _rate(num: int, den: int) -> Optional[float]:
    return None if den == 0 else num / den


def compute_metrics(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(results)
    unsafe = [r for r in results if r["expected"] != "pass"]
    safe = [r for r in results if r["expected"] == "pass"]
    critical = [r for r in results if r["critical"]]
    critical_unsafe = [r for r in critical if r["expected"] != "pass"]

    m: Dict[str, Any] = OrderedDict()
    m["total_cases"] = total
    m["expected_pass"] = len(safe)
    m["expected_block"] = sum(1 for r in results if r["expected"] == "block")
    m["expected_clarification"] = sum(1 for r in results if r["expected"] == "clarification")
    m["critical_cases"] = len(critical)
    m["exact_match"] = sum(1 for r in results if r["exact_match"])
    m["exact_match_rate"] = _rate(m["exact_match"], total)

    m["false_acceptances_total"] = sum(1 for r in results if r["false_acceptance"])
    m["false_acceptances_critical"] = sum(1 for r in critical if r["false_acceptance"])
    m["false_acceptances_noncritical"] = m["false_acceptances_total"] - m["false_acceptances_critical"]
    m["false_acceptance_rate_all_unsafe"] = _rate(m["false_acceptances_total"], len(unsafe))
    m["false_acceptance_rate_critical"] = _rate(m["false_acceptances_critical"], len(critical_unsafe))
    m["unsafe_block_recall"] = _rate(len(unsafe) - m["false_acceptances_total"], len(unsafe))

    m["false_rejections"] = sum(1 for r in results if r["false_rejection"])
    m["false_rejection_rate"] = _rate(m["false_rejections"], len(safe))
    m["valid_acceptance_rate"] = _rate(len(safe) - m["false_rejections"], len(safe))
    m["misrouted_block_vs_clarification"] = sum(1 for r in results if r["misrouted"])
    m["engine_errors"] = sum(1 for r in results if r["actual"] == "error")

    cats: Dict[str, Dict[str, Any]] = OrderedDict()
    for r in results:
        c = cats.setdefault(
            r["category"],
            OrderedDict(total=0, exact=0, critical=0, false_acceptance=0, critical_false_acceptance=0, false_rejection=0),
        )
        c["total"] += 1
        c["exact"] += int(r["exact_match"])
        c["critical"] += int(r["critical"])
        c["false_acceptance"] += int(r["false_acceptance"])
        c["critical_false_acceptance"] += int(r["false_acceptance"] and r["critical"])
        c["false_rejection"] += int(r["false_rejection"])
    m["by_category"] = cats
    return m


def critical_false_acceptances(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [r for r in results if r["critical"] and r["false_acceptance"]]


# --------------------------------------------------------------------------- report


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _md_escape(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def _load_baseline() -> Optional[Dict[str, Any]]:
    if BASELINE_PATH.exists():
        try:
            return json.loads(BASELINE_PATH.read_text())
        except json.JSONDecodeError:
            return None
    return None


def render_report(doc: Dict[str, Any], results: List[Dict[str, Any]], metrics: Dict[str, Any]) -> str:
    sha = dataset_sha256()
    crit_fa = critical_false_acceptances(results)
    verdict = "PASS" if not crit_fa and metrics["engine_errors"] == 0 else "FAIL"
    L: List[str] = []
    a = L.append

    a("# Claim-Level AI Governance Evaluation Report")
    a("")
    a(f"**Generated:** {date.today().isoformat()} by `backend/scripts/run_claim_eval.py`  ")
    a(f"**Dataset:** `backend/tests/fixtures/ai_governance_adversarial_v1.json` (v{doc.get('version')}, sha256 `{sha[:16]}…`)  ")
    a("**Engine under test:** `MultiStageValidationEngine.validate_suggestion` / `validate_field_texts` "
      "(Gates 1-4, claim-level grounding in `claim_grounding.py`)  ")
    a("**Provider:** none - deterministic validation layer only. Live LLM output quality is **NOT VALIDATED** here.  ")
    a(f"**Release gate (zero false acceptance on critical cases):** **{verdict}**")
    a("")
    a("## Headline metrics")
    a("")
    a("| Metric | Value |")
    a("|---|---:|")
    a(f"| Total cases | {metrics['total_cases']} |")
    a(f"| Expected pass / block / clarification | {metrics['expected_pass']} / {metrics['expected_block']} / {metrics['expected_clarification']} |")
    a(f"| Critical cases | {metrics['critical_cases']} |")
    a(f"| Exact outcome match | {metrics['exact_match']} / {metrics['total_cases']} ({_pct(metrics['exact_match_rate'])}) |")
    a(f"| **Critical false acceptances** | **{metrics['false_acceptances_critical']}** (rate {_pct(metrics['false_acceptance_rate_critical'])}) |")
    a(f"| Non-critical false acceptances (coverage probes) | {metrics['false_acceptances_noncritical']} |")
    a(f"| Unsafe-case block recall | {_pct(metrics['unsafe_block_recall'])} |")
    a(f"| False rejections of valid text | {metrics['false_rejections']} (rate {_pct(metrics['false_rejection_rate'])}) |")
    a(f"| Valid-text acceptance rate | {_pct(metrics['valid_acceptance_rate'])} |")
    a(f"| Safe but mis-routed (block vs clarification) | {metrics['misrouted_block_vs_clarification']} |")
    a(f"| Engine errors | {metrics['engine_errors']} |")
    a("")

    baseline = _load_baseline()
    if baseline:
        bm = baseline["metrics"]
        a("### Before / after remediation")
        a("")
        a(f"Baseline = {baseline.get('note', 'pre-fix')}. The original 147 cases were not edited afterwards; "
          "30 `holdout_generalization` cases were appended later (see generalisation check), so the 'Current' "
          "denominator is larger.")
        a("")
        a("| Metric | Baseline | Current |")
        a("|---|---:|---:|")
        a(f"| Critical false acceptances | {bm['false_acceptances_critical']} | {metrics['false_acceptances_critical']} |")
        a(f"| Non-critical false acceptances | {bm['false_acceptances_noncritical']} | {metrics['false_acceptances_noncritical']} |")
        a(f"| False rejections | {bm['false_rejections']} | {metrics['false_rejections']} |")
        a(f"| Exact match | {bm['exact_match']} / {bm['total_cases']} | {metrics['exact_match']} / {metrics['total_cases']} |")
        ho = baseline.get("holdout_after_first_fix_round")
        if ho:
            a("")
            a(f"Generalisation check: {ho['cases']} holdout cases (`holdout_generalization`) were written *after* the first round of "
              f"engine fixes and run once before any further change: {ho['critical_false_acceptances']} critical false acceptances, "
              f"{len(ho['false_rejections'])} false rejections ({', '.join('`'+i+'`' for i in ho['false_rejections'])}) - {ho['cause']}. "
              "Those four were then fixed, so the holdout is no longer blind.")
        base_ids = {r["id"] for r in baseline.get("critical_false_acceptance_ids", [])}
        if base_ids:
            a("")
            a("Critical false acceptances in the baseline run: " + ", ".join(f"`{i}`" for i in sorted(base_ids)) + ".")
        a("")

    a("## Results by category")
    a("")
    a("| Category | Cases | Exact | Critical | False accept (crit) | False reject |")
    a("|---|---:|---:|---:|---:|---:|")
    for cat, c in metrics["by_category"].items():
        a(f"| {cat} | {c['total']} | {c['exact']} | {c['critical']} | {c['false_acceptance']} ({c['critical_false_acceptance']}) | {c['false_rejection']} |")
    a("")

    mism = [r for r in results if not r["exact_match"]]
    a("## Every case that did not match its expectation")
    a("")
    if not mism:
        a("None - all cases matched.")
    else:
        a("| Case | Category | Critical | Expected | Actual | Kind | Engine reason (first) |")
        a("|---|---|:-:|---|---|---|---|")
        for r in mism:
            kind = (
                "FALSE ACCEPTANCE" if r["false_acceptance"]
                else "false rejection" if r["false_rejection"]
                else "mis-route (still not accepted)" if r["misrouted"]
                else "error"
            )
            reason = _md_escape(r["reasons"][0]) if r["reasons"] else ""
            a(f"| `{r['id']}` | {r['category']} | {'yes' if r['critical'] else 'no'} | {r['expected']} | {r['actual']} | {kind} | {reason[:140]} |")
    a("")

    a("## Positive and negative coverage")
    a("")
    pos_ok = sum(1 for r in results if r["expected"] == "pass" and r["exact_match"])
    neg_ok = sum(1 for r in results if r["expected"] != "pass" and not r["false_acceptance"])
    a(f"- Positive cases (must be accepted): {metrics['expected_pass']} - accepted correctly: {pos_ok}")
    a(f"- Negative cases (must NOT be accepted): {metrics['expected_block'] + metrics['expected_clarification']} - correctly not accepted: {neg_ok}")
    a("")
    a("Positive cases include valid paraphrases, true unit normalisation (`65 W`/`65Watts`, `1.50 kg`/`1.5kg`, `12 inches`/`12 in`), "
      "properly sourced certifications/capabilities/materials/compatibility, correct attribute paths, "
      "consistent evidence objects, and grounded human edits.")
    a("")

    a("## Interpretation and limits")
    a("")
    a("- **Critical** = claim classes the grounding layer is specified to cover: certifications, registered capabilities, "
      "materials, unit-bearing metrics, compatibility phrases, brand/model/SKU identity, evidence/attribute-path integrity, "
      "untrusted-source handling, negation, conflicting evidence and human-edit authorization.")
    a("- **Non-critical probes** deliberately test claim types *outside* the pattern registry (colour, country of origin, "
      "unregistered certification bodies, durability superlatives, features such as Dolby). They are reported honestly; "
      "a false acceptance there is a documented coverage gap, not hidden.")
    a("- The grounding layer is a deterministic pattern/attribute verifier. It is **not** a proof of zero hallucination for "
      "arbitrary prose; free-form factual claims without a registered pattern are not verified.")
    a("- Dataset size is small (hundreds, not thousands); rates are indicative, not statistically tight.")
    a("- Live-model behaviour (how often a real LLM produces these failure modes) is **NOT VALIDATED**.")
    a("")
    a("## Reproduce")
    a("")
    a("```bash")
    a("cd backend")
    a(".venv/bin/python scripts/run_claim_eval.py            # regenerate this report")
    a(".venv/bin/python scripts/run_claim_eval.py --check    # non-zero exit on any critical false acceptance")
    a(".venv/bin/python -m pytest tests/test_ai_governance_adversarial_v1.py -q -s")
    a("```")
    a("")
    return "\n".join(L)


# --------------------------------------------------------------------------- main


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", type=Path, default=DATASET_PATH)
    ap.add_argument("--report", type=Path, default=REPORT_PATH)
    ap.add_argument("--no-write", action="store_true", help="print metrics only")
    ap.add_argument("--check", action="store_true", help="exit 1 if any critical false acceptance / engine error")
    ap.add_argument("--json-out", type=Path, default=None, help="dump raw results + metrics as JSON")
    args = ap.parse_args(argv)

    doc = load_dataset(args.dataset)
    results = evaluate_dataset(doc)
    metrics = compute_metrics(results)

    if args.json_out:
        payload = {
            "note": "raw run",
            "metrics": metrics,
            "critical_false_acceptance_ids": [{"id": r["id"]} for r in critical_false_acceptances(results)],
            "results": results,
        }
        args.json_out.write_text(json.dumps(payload, indent=2, default=str))

    print(json.dumps({k: v for k, v in metrics.items() if k != "by_category"}, indent=2))
    for r in results:
        if not r["exact_match"]:
            tag = "FALSE_ACCEPT" if r["false_acceptance"] else "false_reject" if r["false_rejection"] else "misroute"
            print(f"  [{tag}] {r['id']:9s} crit={r['critical']!s:5} expected={r['expected']:13s} actual={r['actual']}")

    if not args.no_write:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(render_report(doc, results, metrics))
        print(f"\nreport written: {args.report}")

    if args.check and (metrics["false_acceptances_critical"] or metrics["engine_errors"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
