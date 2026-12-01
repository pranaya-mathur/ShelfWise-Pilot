# Architectural Decisions — Core Hardening

## ADR-001: Centralized canonical hashing (SW-005)

**Decision:** Introduce `app.core.canonical` with `CANONICAL_HASH_VERSION=v2`, content fingerprint (excludes provenance keys), and full snapshot hash.

**Rationale:** Catalog URL/seed paths previously used spaced `json.dumps`; review/Shopify used compact separators, causing false conflicts.

**Compatibility:** New writes use content fingerprints. Changeset pinning uses content fingerprint so provenance-only re-fetches do not invalidate approvals.

## ADR-002: Store-scoped product identity (SW-006)

**Decision:** Authoritative identity is `(org_id, store_id, sku)` with optional `(store_id, external_product_id)` uniqueness. Duplicate rows are renamed with `-dup-<id>` before index creation (non-destructive).

## ADR-003: Soft tenancy + RBAC coexistence (SW-010)

**Decision:** JWT-authenticated requests always enforce the permission matrix. Soft header tenancy remains local-only and is treated as elevated demo access when no JWT is present.

**Roles:** `owner`, `admin`, `catalog_manager`, `reviewer`, `publisher`, `viewer` (+ aliases `editor`→`catalog_manager`).

## ADR-004: Demo isolation (SW-009)

**Decision:** Never auto-seed during audit. Seed endpoint requires `ENVIRONMENT=local` + `catalog.seed_demo`. Shopify status GET never creates demo stores.
