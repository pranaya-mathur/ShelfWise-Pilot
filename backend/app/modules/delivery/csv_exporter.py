import csv
import hashlib
import io
from typing import Any, Dict, List, Optional, Tuple
from app.modules.catalog.models import Product, ProductVersion
from app.modules.review.models import ApprovedChangeset
from app.modules.audit.models import AuditResult


class CorrectedCSVExporter:
    """
    Step 6.1: Corrected CSV Catalog Exporter per Blueprint Section 05 & 0B.
    Merges original source snapshots with approved changesets while preserving
    strict field isolation, and injects cryptographic traceability headers.
    """

    @classmethod
    def export_catalog(
        cls,
        products_data: List[Dict[str, Any]],
        include_traceability: bool = True,
    ) -> Tuple[bytes, int, str]:
        """
        Executes memory-bounded CSV generation.
        products_data is a list of dicts:
        {
            "product": Product,
            "version": ProductVersion,
            "changeset": Optional[ApprovedChangeset],
            "audit_result": Optional[AuditResult],
        }
        Returns: (csv_bytes, record_count, sha256_checksum)
        """
        if not products_data:
            # Empty CSV with standard headers
            header_row = ["sku", "title", "description", "brand", "model", "category", "price"]
            if include_traceability:
                header_row.extend([
                    "_shelfwise_source_hash",
                    "_shelfwise_audit_score",
                    "_shelfwise_patch_status",
                    "_shelfwise_modified_fields",
                ])
            output = io.StringIO()
            writer = csv.DictWriter(output, fieldnames=header_row)
            writer.writeheader()
            content = output.getvalue().encode("utf-8")
            checksum = hashlib.sha256(content).hexdigest()
            return content, 0, checksum

        # 1. Collect all distinct columns across source snapshots
        all_columns_set = set()
        rows_to_export: List[Dict[str, Any]] = []

        for item in products_data:
            prod: Product = item["product"]
            version: ProductVersion = item["version"]
            changeset: Optional[ApprovedChangeset] = item.get("changeset")
            audit_res: Optional[AuditResult] = item.get("audit_result")

            snapshot = dict(version.source_snapshot)
            all_columns_set.update(snapshot.keys())

            modified_fields: List[str] = []
            # Caller may pre-classify eligibility (SW-007): APPLIED / SKIPPED_STALE / CONFLICTED
            patch_status = item.get("patch_status") or "ORIGINAL_SNAPSHOT"

            # Merge approved changeset only when explicitly eligible
            eligible = item.get("changeset_eligible", True)
            if eligible and changeset and changeset.applied_patch and patch_status != "SKIPPED_STALE":
                for field, new_val in changeset.applied_patch.items():
                    if new_val is not None:
                        snapshot[field] = new_val
                        modified_fields.append(field)
                if modified_fields:
                    patch_status = "APPROVED_PATCH_APPLIED"
            elif changeset and not eligible:
                patch_status = patch_status if patch_status != "ORIGINAL_SNAPSHOT" else "SKIPPED_STALE"

            # Inject audit score and source hash
            audit_score = audit_res.score if audit_res else 0

            export_row = dict(snapshot)
            export_row["sku"] = prod.sku
            if prod.category and "category" not in export_row:
                export_row["category"] = prod.category

            if include_traceability:
                export_row["_shelfwise_source_hash"] = version.checksum
                export_row["_shelfwise_audit_score"] = audit_score
                export_row["_shelfwise_patch_status"] = patch_status
                export_row["_shelfwise_modified_fields"] = ",".join(sorted(modified_fields))

            rows_to_export.append(export_row)

        # 2. Build clean fieldnames order: Standard columns first, then custom, then metadata
        priority_cols = ["sku", "title", "description", "brand", "model", "category", "price", "currency", "availability"]
        ordered_fieldnames = [c for c in priority_cols if c in all_columns_set or c == "sku"]

        # Remaining merchant columns
        remaining_cols = sorted([c for c in all_columns_set if c not in ordered_fieldnames])
        ordered_fieldnames.extend(remaining_cols)

        # Traceability metadata columns at the end
        if include_traceability:
            trace_cols = [
                "_shelfwise_source_hash",
                "_shelfwise_audit_score",
                "_shelfwise_patch_status",
                "_shelfwise_modified_fields",
            ]
            for tc in trace_cols:
                if tc not in ordered_fieldnames:
                    ordered_fieldnames.append(tc)

        # 3. Write CSV output in memory-bounded stream
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=ordered_fieldnames, extrasaction="ignore")
        writer.writeheader()

        # Write in 500-row chunks
        chunk_size = 500
        for i in range(0, len(rows_to_export), chunk_size):
            chunk = rows_to_export[i:i + chunk_size]
            writer.writerows(chunk)

        csv_content = output.getvalue().encode("utf-8")
        checksum = hashlib.sha256(csv_content).hexdigest()

        return csv_content, len(rows_to_export), checksum

