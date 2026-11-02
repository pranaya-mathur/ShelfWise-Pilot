# SRE Runbook 01: Dead-Letter Queue (DLQ) & Poison Pill Quarantine

**System:** ShelfWise Catalog Processing Pipeline  
**Severity:** P2 / High  
**Objective:** Safely isolate malformed, non-conforming, or corrupt catalog rows from SQS/ingestion queues without dropping merchant data or blocking healthy ingestion batches.

---

## 1. Symptoms & Alert Triggers

- **CloudWatch Alert:** `DLQ_Depth_High` (MessageCount > 0 in `shelfwise-catalog-ingestion-dlq`).
- **Log Signature:**
  ```json
  {"level": "ERROR", "module": "parser", "event": "POISON_PILL_DETECTED", "error": "Malformed UTF-8 encoding or corrupted CSV delimiter"}
  ```
- **Platform Indicator:** `catalog_imports.status = 'FAILED'` with `error_summary` containing unrecoverable schema drift.

---

## 2. Immediate Quarantine & Triage Workflow

```mermaid
flowchart TD
    Alert["DLQ Alarm Triggered"] --> ReadMsg["Read Message from DLQ (No-Ack Peek)"]
    ReadMsg --> ParseErr{"Is Error Known Schema / Format Mismatch?"}
    ParseErr -->|Row Level Delimiter Issue| IsolateRow["Quarantine Row into row_error_ledger"]
    ParseErr -->|Systemic Encoding Issue| Reencode["Sanitize Character Encoding (UTF-8)"]
    ParseErr -->|Malformed JSON / Corrupt S3| DropToCold["Move to S3 Cold Quarantine Bucket"]
    IsolateRow --> Redrive["Redrive Healthy SQS Batch"]
    Reencode --> Redrive
```

### Action Steps:
1. **Inspect Dead-Letter Envelope:**
   ```bash
   aws sqs receive-message \
     --queue-url https://sqs.us-east-1.amazonaws.com/123456789/shelfwise-catalog-ingestion-dlq \
     --attribute-names All --message-attribute-names All --max-number-of-messages 1
   ```
2. **Identify Target Tenant & Import Job:**
   - Extract `org_id` and `import_id` from message payload attributes.
   - Verify tenant boundary: do not cross-post messages between tenant DLQs.
3. **Analyze Root Cause:**
   - Inspect `row_error_ledger` table in Postgres for row index and unparsed byte offsets:
     ```sql
     SELECT row_index, raw_content, error_reason 
     FROM import_row_errors 
     WHERE import_id = '<IMPORT_ID>' 
     ORDER BY row_index ASC LIMIT 20;
     ```
4. **Execute Safe Redrive:**
   - If the poison pill was caused by a temporary network timeout, execute redrive back to standard queue:
     ```bash
     aws sqs start-message-move-task \
       --source-arn arn:aws:sqs:us-east-1:123456789:shelfwise-catalog-ingestion-dlq \
       --destination-arn arn:aws:sqs:us-east-1:123456789:shelfwise-catalog-ingestion-queue
     ```

