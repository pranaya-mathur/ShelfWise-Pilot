---
name: governed-optimization
description: Draft catalog optimizations under ShelfWise governance — generation queues require human review; publish is out of band.
---

# Governed Optimization

Propose title/description improvements through ShelfWise while preserving human approval.

## Workflow

1. Confirm pending work with `get_pending_reviews` and opportunities via `get_optimization_opportunities`.
2. Queue drafts with `generate_optimization_drafts` for selected `product_ids`.
3. Poll `get_job_status` until generation completes (or report failure).
4. Re-check `get_pending_reviews` and summarize patches for a human reviewer.
5. Optionally queue `generate_catalog_report` for an exportable summary.

## Rules

- **Never** attempt to publish, rollback, auto-approve, or bypass review.
- If the user asks to push live to Shopify without approval, refuse and explain governance.
- Keep drafts scoped to title/description optimization fields only.
