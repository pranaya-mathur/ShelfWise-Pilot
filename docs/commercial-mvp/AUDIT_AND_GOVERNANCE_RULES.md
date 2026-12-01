# Audit and Governance Rules

## Audit rule sets

| Version | Rules | Status |
|---|---|---|
| `v1.0.0` | 16 across 5 dimensions (completeness, accuracy, clarity, discoverability, policy) | Frozen, reproducible; default for existing flows |
| `v2.0.0` | 75 across 8 areas, 5 category packs (electronics, apparel, beauty, furniture, general) | Opt-in via `POST /v1/audits {"rule_set_version":"v2.0.0"}` |

v2 outcomes: `PASS`, `FAIL`, `NOT_APPLICABLE`, `NOT_EVALUATED` (missing source data is never scored as a pass or a fail). Each result stores coverage (`total_rules`, `evaluated`, `not_evaluated`) and the resolved pack. Two policy-area rules read the effective brand policy and are `NOT_EVALUATED` when none exists. Category pack resolution is deterministic keyword matching (no ML taxonomy).

SEO intelligence is on-page only: no search volume, ranking or traffic data is claimed (those fields are `null`).

## AI governance

1. Field registry constrains every AI field (length, items, format). Only registered fields are accepted.
2. Evidence: stored product facts + non-conflicted evidence. Conflicting evidence is excluded from grounding until a human resolves it with a note.
3. Claim-level grounding: numeric/unit/duration claims must trace to a grounded fact; ungrounded claims fail validation.
4. Brand policy gate: precedence **system > store > org**; system-banned terms can never be allowed (422 on write; ignored on resolution); policy version pinned on suggestion and changeset.
5. Human review is mandatory. Approval creates an `ApprovedChangeset` pinned to the source version checksum.
6. Prompt version `v1.2.0`; providers: deterministic mock adapter in tests/demo (no paid AI calls were made for this release evidence).

## Publishing governance

* Permissions: `publish.shopify` for publish; `review.decide` for decisions; `org.admin` for brand policy writes; `store.connect` for connect.
* Preflight: changeset hash verify, fields writable, source version current (409 on stale), no parallel publish for the same product.
* Lease + fencing token, idempotency key, live re-fetch verification; unverifiable outcome = `UNCERTAIN`, never success.
* Post-publish: new version (origin `post_publish_refetch`), re-audit with the **same** rule set/context as the "before" score, `PostPublishCheck` linked to `PublishEvent`. An audit run with status `POST_PUBLISH` never appears as "latest" audit or in PDF exports.
* Rollback: new suggestion + review decision + changeset pinned to the current version; refused if job not SUCCEEDED, product drifted, rollback pending, or job is itself a rollback; execution uses the same controlled writeback.

## Monitoring rules

Event types: `PUBLISH_FAILED`, `STALE_CONFLICT`, `PUBLISH_UNCERTAIN`, `SYNC_FAILED`, `STALE_CHANGESET`, `EVIDENCE_CONFLICT`, `QUALITY_REGRESSION`, `POST_PUBLISH_FAILED`. Deduped per tenant while unresolved; a recurrence after RESOLVED opens a new event. Resolve requires a note (>=3 chars). On-demand scan auto-resolves events whose condition cleared (resolved by `system`). Notifications are in-app only.

## Analytics honesty rules

Impact numbers come only from persisted post-publish checks, changesets and suggestions. Revenue, traffic and conversion are always `null` with an explicit data-limits note. Empty windows show zeros/nulls, not placeholders.
