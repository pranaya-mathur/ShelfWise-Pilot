# Regression Test Report

**Branch:** `feature/shelfwise-core-hardening`  
**Date:** 2026-12-01

## Commands

```bash
backend/.venv/bin/pytest backend/tests/ -q --tb=line
cd frontend && ./node_modules/.bin/tsc --noEmit -p tsconfig.json
npm --prefix frontend run build
```

## Results

| Suite | Result |
|---|---|
| Backend pytest | **126 passed, 0 failed** (20.64s) |
| Frontend `tsc --noEmit` | **PASS** |
| Frontend `next build` | **PASS** |
| Frontend `next lint` | NOT CONFIGURED (no ESLint config in repo) |

## Baseline comparison

| Metric | Baseline | Final |
|---|---|---|
| Passed | 98 | 126 |
| Failed | 8 | 0 |
| SSRF bridge failures | 3 | 0 |
| Shopify env-coupled failures | 5 | 0 (tests isolate mock + clear OAuth creds) |

## New / expanded coverage

- `test_canonical_hashing.py`
- `test_rbac_permissions.py`
- `test_demo_isolation.py`
- `test_ai_governance_hardening.py` (10 adversarial cases)
