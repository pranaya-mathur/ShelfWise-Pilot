# SRE Runbook 04: Disaster Recovery, Backup & Point-in-Time Recovery (PITR)

**System:** PostgreSQL Relational Database & S3 Storage Architecture  
**Target RPO (Recovery Point Objective):** $\le 15\text{ minutes}$  
**Target RTO (Recovery Time Objective):** $\le 60\text{ minutes}$  
**Severity:** P1 / Critical Disaster Recovery  

---

## 1. Architectural Backup Strategy

1. **Amazon RDS PostgreSQL 16 (Multi-AZ):**
   - Automated daily snapshots retained for 35 days.
   - Continuous WAL (Write-Ahead Logging) archiving enabling Point-in-Time Recovery (PITR) to any second within the retention window.
2. **Amazon S3 Catalog Bucket:**
   - S3 Object Versioning enabled on all ingestion and export buckets.
   - Cross-Region Replication (CRR) configured to disaster recovery region (`us-west-2`).
   - S3 Lifecycle Rule: Transition raw imports older than 90 days to Glacier Flexible Retrieval.

---

## 2. Disaster Recovery Execution Workflow

```mermaid
sequenceDiagram
    autonumber
    actor SRE as Incident Commander
    participant RDS as AWS RDS PostgreSQL
    participant S3 as AWS S3 Storage
    participant App as FastAPI Backend Service

    SRE->>RDS: Initiate PITR Restore to timestamp (T - 15m)
    RDS-->>SRE: New DB Instance Available (e.g. rds-restored-shelfwise)
    SRE->>S3: Validate S3 Ingestion & Export Object Checksums
    S3-->>SRE: Cryptographic Checksum Integrity Confirmed
    SRE->>App: Update DATABASE_URL environment secret
    SRE->>App: Restart Application & Trigger /v1/observability/readiness
    App-->>SRE: Status: READY (Subsystems UP)
```

### Action Steps:
1. **Restore RDS Database via PITR:**
   ```bash
   aws rds restore-db-instance-to-point-in-time \
     --source-db-instance-identifier shelfwise-prod-primary \
     --target-db-instance-identifier shelfwise-prod-restored \
     --restore-time 2026-11-02T16:00:00Z \
     --db-instance-class db.r6g.xlarge \
     --multi-az
   ```
2. **Verify SHA-256 Snapshot Integrity:**
   - Run verification query comparing `product_versions.checksum` with computed checksums in the restored database.
3. **Smoke Test Health Probes:**
   - Execute readiness check:
     ```bash
     curl -s http://127.0.0.1:8000/v1/observability/readiness | jq .
     ```
   - Confirm all subsystems (`database`, `rules_engine`, `encryption`, `storage`) report `status: UP`.

