# SRE Runbook 02: Concurrency Version Drift & STALE_CONFLICT Resolution

**System:** ShelfWise Controlled Writeback Engine (Shopify)  
**Severity:** P3 / Normal Operational Event  
**Objective:** Resolve `CONCURRENCY_CONFLICT` alerts where live Shopify store products were modified externally by merchants while human review was in progress.

---

## 1. Architectural Guard Invariant

ShelfWise enforces strict preflight live hash verification before submitting any mutation to Shopify. If:
$$\text{live\_hash} \neq \text{approved\_changeset.source\_version\_hash}$$
The writeback engine **aborts immediately**, marks the publish job `FAILED`, and transitions the changeset status to `STALE_CONFLICT`. Under no circumstances should live merchant edits be silently overwritten.

---

## 2. Triage & Remediation Workflow

```mermaid
flowchart TD
    Conflict["Publish Job: FAILED (CONCURRENCY_CONFLICT)"]
    Flag["Changeset Flagged as STALE_CONFLICT"]
    Conflict --> Flag
    Flag --> LiveSync["Step 1: Trigger Live Catalog Read-Sync"]
    LiveSync --> GenNewVer["New ProductVersion Created with Current live_hash"]
    GenNewVer --> ReAudit["Step 2: Deterministic 5-Dimension Re-Audit"]
    ReAudit --> CheckStillIssue{"Are Issues Still Present in Live Product?"}
    CheckStillIssue -->|Merchant Already Fixed| Resolve["Auto-Resolve: Mark Changeset SUPERSEDED"]
    CheckStillIssue -->|Issues Still Persist| ReGenerate["Step 3: Grounded AI Re-Generation on New Version"]
    ReGenerate --> ReReview["Present Re-Evaluated Diff to Reviewer"]
```

### Action Steps:
1. **Locate Conflicted Changeset & Product:**
   ```sql
   SELECT id, product_id, sku, source_version_hash, status 
   FROM approved_changesets 
   WHERE status = 'STALE_CONFLICT' AND org_id = '<ORG_ID>';
   ```
2. **Trigger Immediate Shopify Catalog Read-Sync:**
   - Execute POST request to read the latest state from Shopify:
     ```bash
     curl -X POST "http://127.0.0.1:8000/v1/stores/shopify/sync" \
       -H "Content-Type: application/json" \
       -H "X-Tenant-Id: <ORG_ID>" \
       -d '{"limit": 10}'
     ```
3. **Compare Live Snapshot with Proposed Patch:**
   - Verify whether the merchant's live edit addressed the diagnostic issue (e.g. merchant added missing dimensions or brand name).
4. **Re-Audit and Fresh Suggestion:**
   - Trigger deterministic audit on the new `ProductVersion`.
   - If issues still persist, generate a new suggestion anchored on the latest `source_snapshot` so the reviewer can approve the updated diff.

