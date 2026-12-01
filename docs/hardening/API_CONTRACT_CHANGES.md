# API Contract Changes

## Additive / compatible

- Seed response includes `data_mode: "demo"`.
- Suggestion `proposed_patch` may include `schema_version`, `claim_evidence`.
- Suggestion `validation_result` now stores full aggregate (`gates`, `claim_evidence`, `reasons`, `passed_all`, `status`) — previously gates-only.
- Review decision `custom_edits` may include `_revalidation` metadata after successful approval.
- Publish job status may be `UNCERTAIN` when post-write re-fetch fails after mutation.
- Export BUNDLE produces `application/zip` artifact (CSV + PDF + manifest).
- URL import idempotency key conflict with different payload → **409 Conflict**.

## Behavioral hardening (breaking for misuse)

- PDF export without an audit run → **400** (no fabricated scores).
- Shopify status without connected store → **404** (no demo store auto-create).
- Demo seed outside `ENVIRONMENT=local` → **403**.
- JWT viewers cannot export/approve/publish → **403**.
- Human edits failing Gates 2–4 → **400** with field-level reasons (no changeset created).

## Unchanged

- Primary route paths under `/v1` remain stable.
- Soft tenancy via `X-Org-Id` still works in local mode only.
