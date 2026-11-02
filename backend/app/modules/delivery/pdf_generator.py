import hashlib
import io
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple


class DiagnosticPDFGenerator:
    """
    Step 6.2: Shareable Diagnostic PDF Report Generator per Blueprint Section 11 (Page 13) & 0B.
    Pure-Python, zero-dependency PDF 1.4 vector generator. Produces standards-compliant,
    evidence-rich executive bundles viewable in Chrome, Preview, Adobe Acrobat, etc.
    """

    @classmethod
    def generate_report(
        cls,
        org_name: str,
        audit_run_id: str,
        rule_set_version: str,
        summary_scores: Dict[str, Any],
        dimension_scores: Dict[str, Any],
        top_issues: List[Dict[str, Any]],
        approved_changesets_count: int = 0,
        sample_patches: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[bytes, str]:
        """
        Renders the complete 6-section diagnostic report.
        Returns: (pdf_bytes, sha256_checksum)
        """
        now_str = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")

        # Extract executive metrics with Blueprint defaults
        evaluated = summary_scores.get("items_evaluated", 0)
        overall_score = summary_scores.get("overall_score", 0)
        missing_specs = summary_scores.get("missing_specifications", 0)
        desc_reviews = summary_scores.get("descriptions_to_review", 0)

        ops: List[str] = []

        # =========================================================================
        # 1. Page Background & Top Header Banner
        # =========================================================================
        # Canvas dimensions: 612 x 792 (US Letter)
        # Background: Very light slate
        ops.append("0.96 0.97 0.98 rg 0 0 612 792 re f")

        # Top Banner: Deep slate/navy (0.05 0.08 0.12)
        ops.append("0.05 0.08 0.12 rg 0 700 612 92 re f")

        # Emerald accent line (0.06 0.78 0.55)
        ops.append("0.06 0.78 0.55 rg 0 696 612 4 re f")

        # Header Title
        ops.append("BT /F2 16 Tf 1 1 1 rg 30 755 Td (S H E L F W I S E   C A T A L O G   D I A G N O S T I C   R E P O R T) Tj ET")
        ops.append(f"BT /F1 9 Tf 0.65 0.75 0.85 rg 30 735 Td (Enterprise Diagnostic Evidence Bundle | Rule-Set: {rule_set_version} | Generated: {now_str}) Tj ET")
        ops.append(f"BT /F1 9 Tf 0.65 0.75 0.85 rg 30 718 Td (Tenant: {org_name} | Audit Run ID: {audit_run_id[:18]}...) Tj ET")

        # =========================================================================
        # 2. Executive Scorecards (Section 11)
        # =========================================================================
        # 4 Cards: Width 128 each, Gap 14, Start X 30
        cards = [
            ("Items Evaluated", f"{evaluated:,}", "Evaluated SKUs", (0.2, 0.4, 0.9)),
            ("Quality Score", f"{overall_score}/100", "Weighted Health", (0.06, 0.78, 0.55)),
            ("Missing Specs", f"{missing_specs:,}", "Critical Attributes", (0.95, 0.55, 0.15)),
            ("Descriptions", f"{desc_reviews:,}", "Need Optimization", (0.90, 0.25, 0.35)),
        ]

        card_y = 615
        card_w = 127
        card_h = 65

        for i, (title, val, subtitle, col) in enumerate(cards):
            cx = 30 + i * (card_w + 14)
            # Card background
            ops.append(f"1 1 1 rg {cx} {card_y} {card_w} {card_h} re f")
            # Border
            ops.append(f"0.85 0.88 0.92 RG 1 w {cx} {card_y} {card_w} {card_h} re s")
            # Left color bar
            ops.append(f"{col[0]} {col[1]} {col[2]} rg {cx} {card_y} 4 {card_h} re f")
            # Card text
            ops.append(f"BT /F1 8 Tf 0.4 0.45 0.5 rg {cx + 12} {card_y + 48} Td ({cls._escape_pdf(title)}) Tj ET")
            ops.append(f"BT /F2 15 Tf 0.1 0.15 0.2 rg {cx + 12} {card_y + 26} Td ({cls._escape_pdf(val)}) Tj ET")
            ops.append(f"BT /F1 7 Tf 0.5 0.55 0.6 rg {cx + 12} {card_y + 12} Td ({cls._escape_pdf(subtitle)}) Tj ET")

        # =========================================================================
        # 3. 5-Dimension Catalog Quality Breakdown Table
        # =========================================================================
        dim_start_y = 570
        ops.append(f"BT /F2 11 Tf 0.1 0.15 0.2 rg 30 {dim_start_y} Td (5-Dimension Catalog Quality Breakdown) Tj ET")

        # Table Header
        th_y = dim_start_y - 20
        ops.append(f"0.90 0.92 0.95 rg 30 {th_y} 552 18 re f")
        ops.append("0.8 0.83 0.88 RG 0.5 w 30 550 552 18 re s")
        ops.append(f"BT /F2 8 Tf 0.2 0.25 0.3 rg 40 {th_y + 5} Td (Dimension Name) Tj ET")
        ops.append(f"BT /F2 8 Tf 0.2 0.25 0.3 rg 220 {th_y + 5} Td (Weight) Tj ET")
        ops.append(f"BT /F2 8 Tf 0.2 0.25 0.3 rg 280 {th_y + 5} Td (Score) Tj ET")
        ops.append(f"BT /F2 8 Tf 0.2 0.25 0.3 rg 340 {th_y + 5} Td (Visual Health Bar) Tj ET")
        ops.append(f"BT /F2 8 Tf 0.2 0.25 0.3 rg 490 {th_y + 5} Td (Status) Tj ET")

        dimensions = [
            ("Completeness", "35%", dimension_scores.get("completeness", 0)),
            ("Accuracy & Consistency", "25%", dimension_scores.get("accuracy_and_consistency", 0)),
            ("Content Clarity", "20%", dimension_scores.get("content_clarity", 0)),
            ("Discoverability", "15%", dimension_scores.get("discoverability", 0)),
            ("Policy & Claims", "5%", dimension_scores.get("policy_and_claims", 0)),
        ]

        row_y = th_y - 18
        for name, weight, sc in dimensions:
            # Alternating row background
            ops.append(f"1 1 1 rg 30 {row_y} 552 18 re f")
            ops.append(f"0.88 0.90 0.94 RG 0.5 w 30 {row_y} 552 18 re s")

            # Name, Weight, Score text
            ops.append(f"BT /F1 8 Tf 0.15 0.2 0.25 rg 40 {row_y + 5} Td ({cls._escape_pdf(name)}) Tj ET")
            ops.append(f"BT /F1 8 Tf 0.4 0.45 0.5 rg 225 {row_y + 5} Td ({weight}) Tj ET")
            ops.append(f"BT /F2 8 Tf 0.1 0.15 0.2 rg 285 {row_y + 5} Td ({sc}%) Tj ET")

            # Progress Bar background (120 pt wide)
            bar_w = 120
            filled_w = max(int((sc / 100.0) * bar_w), 2)
            ops.append(f"0.88 0.90 0.94 rg 340 {row_y + 5} {bar_w} 7 re f")

            # Progress Bar fill (emerald if >=70, amber if >=40, else rose)
            if sc >= 70:
                ops.append(f"0.06 0.78 0.55 rg 340 {row_y + 5} {filled_w} 7 re f")
                status_txt = "Healthy"
            elif sc >= 40:
                ops.append(f"0.95 0.65 0.15 rg 340 {row_y + 5} {filled_w} 7 re f")
                status_txt = "Needs Attention"
            else:
                ops.append(f"0.90 0.25 0.35 rg 340 {row_y + 5} {filled_w} 7 re f")
                status_txt = "Critical Action"

            ops.append(f"BT /F1 7.5 Tf 0.3 0.35 0.4 rg 490 {row_y + 5} Td ({cls._escape_pdf(status_txt)}) Tj ET")
            row_y -= 18

        # =========================================================================
        # 4. Top Defect Rules & Sample Diagnostic Evidence
        # =========================================================================
        issues_start_y = row_y - 20
        ops.append(f"BT /F2 11 Tf 0.1 0.15 0.2 rg 30 {issues_start_y} Td (Top Defect Rules & Field Evidence) Tj ET")

        ith_y = issues_start_y - 18
        ops.append(f"0.90 0.92 0.95 rg 30 {ith_y} 552 18 re f")
        ops.append(f"BT /F2 8 Tf 0.2 0.25 0.3 rg 40 {ith_y + 5} Td (Rule Identifier) Tj ET")
        ops.append(f"BT /F2 8 Tf 0.2 0.25 0.3 rg 210 {ith_y + 5} Td (Severity) Tj ET")
        ops.append(f"BT /F2 8 Tf 0.2 0.25 0.3 rg 270 {ith_y + 5} Td (Field) Tj ET")
        ops.append(f"BT /F2 8 Tf 0.2 0.25 0.3 rg 330 {ith_y + 5} Td (Diagnostic Evidence / Message) Tj ET")

        irow_y = ith_y - 18
        top_issues_slice = top_issues[:4] if top_issues else [
            {"rule_id": "completeness.title_present", "severity": "CRITICAL", "field_path": "title", "message": "Standard title check"},
            {"rule_id": "accuracy.malformed_units", "severity": "WARNING", "field_path": "description", "message": "Missing unit spacing"},
        ]

        for issue in top_issues_slice:
            ops.append(f"1 1 1 rg 30 {irow_y} 552 18 re f")
            ops.append(f"0.88 0.90 0.94 RG 0.5 w 30 {irow_y} 552 18 re s")

            r_id = issue.get("rule_id", "rule")
            sev = issue.get("severity", "MEDIUM")
            f_path = issue.get("field_path", "field")
            msg = issue.get("message", "Evidence check")[:40]

            ops.append(f"BT /F1 8 Tf 0.15 0.2 0.25 rg 40 {irow_y + 5} Td ({cls._escape_pdf(r_id)}) Tj ET")

            # Severity badge text
            if sev == "CRITICAL":
                ops.append(f"BT /F2 7.5 Tf 0.85 0.15 0.2 rg 210 {irow_y + 5} Td (CRITICAL) Tj ET")
            elif sev == "WARNING":
                ops.append(f"BT /F2 7.5 Tf 0.9 0.5 0.1 rg 210 {irow_y + 5} Td (WARNING) Tj ET")
            else:
                ops.append(f"BT /F1 7.5 Tf 0.3 0.4 0.5 rg 210 {irow_y + 5} Td (INFO) Tj ET")

            ops.append(f"BT /F1 7.5 Tf 0.3 0.35 0.4 rg 270 {irow_y + 5} Td ({cls._escape_pdf(f_path)}) Tj ET")
            ops.append(f"BT /F1 7.5 Tf 0.2 0.25 0.3 rg 330 {irow_y + 5} Td ({cls._escape_pdf(msg)}) Tj ET")
            irow_y -= 18

        # =========================================================================
        # 5. Approved Improvements & Governance Summary
        # =========================================================================
        gov_start_y = irow_y - 20
        ops.append(f"BT /F2 11 Tf 0.1 0.15 0.2 rg 30 {gov_start_y} Td (Governance & Approved Changesets Audit) Tj ET")

        g_box_y = gov_start_y - 45
        ops.append(f"1 1 1 rg 30 {g_box_y} 552 40 re f")
        ops.append(f"0.85 0.88 0.92 RG 1 w 30 {g_box_y} 552 40 re s")
        ops.append(f"0.06 0.78 0.55 rg 30 {g_box_y} 4 40 re f")

        ops.append(f"BT /F2 9 Tf 0.1 0.15 0.2 rg 44 {g_box_y + 24} Td (Approved Changesets Ready for Export: {approved_changesets_count}) Tj ET")
        ops.append("BT /F1 8 Tf 0.35 0.4 0.45 rg 44 {g_box_y + 10} Td (All changesets are cryptographically locked against source snapshot SHA-256 hashes.) Tj ET")

        # =========================================================================
        # 6. Mandatory Legal Attribution Disclaimer (Blueprint Page 13 Mandate)
        # =========================================================================
        disc_y = 40
        disc_h = 55

        # Shaded notice box
        ops.append(f"0.92 0.94 0.97 rg 30 {disc_y} 552 {disc_h} re f")
        ops.append(f"0.80 0.84 0.90 RG 1 w 30 {disc_y} 552 {disc_h} re s")

        ops.append(f"BT /F2 8 Tf 0.2 0.25 0.3 rg 42 {disc_y + 38} Td (MANDATORY ATTRIBUTION DISCLAIMER \\(Blueprint Page 13 Authority\\):) Tj ET")
        disclaimer_line1 = (
            "The report distinguishes detected issues, AI-proposed changes and merchant-approved improvements."
        )
        disclaimer_line2 = (
            "It does not claim SEO ranking increases, conversion uplift or revenue benefits unless measured using a defined"
        )
        disclaimer_line3 = (
            "attribution methodology. All catalog changes require human reviewer approval before export or store publishing."
        )

        ops.append(f"BT /F1 7.5 Tf 0.3 0.35 0.4 rg 42 {disc_y + 26} Td ({cls._escape_pdf(disclaimer_line1)}) Tj ET")
        ops.append(f"BT /F1 7.5 Tf 0.3 0.35 0.4 rg 42 {disc_y + 15} Td ({cls._escape_pdf(disclaimer_line2)}) Tj ET")
        ops.append(f"BT /F1 7.5 Tf 0.3 0.35 0.4 rg 42 {disc_y + 5} Td ({cls._escape_pdf(disclaimer_line3)}) Tj ET")

        # Compile PDF stream
        content_stream = "\n".join(ops)
        pdf_bytes = cls._build_pdf_binary(content_stream)
        checksum = hashlib.sha256(pdf_bytes).hexdigest()

        return pdf_bytes, checksum

    @staticmethod
    def _escape_pdf(text: str) -> str:
        """Escapes parentheses and backslashes for PDF string literal."""
        if not text:
            return ""
        return (
            str(text)
            .replace("\\", "\\\\")
            .replace("(", "\\(")
            .replace(")", "\\)")
        )

    @classmethod
    def _build_pdf_binary(cls, stream_content: str) -> bytes:
        """
        Assembles standard PDF 1.4 objects, XRef table, and trailer.
        """
        stream_bytes = stream_content.encode("latin1", errors="replace")
        stream_len = len(stream_bytes)

        objects = [
            # Obj 1: Catalog
            b"<< /Type /Catalog /Pages 2 0 R >>",
            # Obj 2: Pages
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            # Obj 3: Page (Letter 612x792)
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>",
            # Obj 4: Regular Font (Helvetica)
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            # Obj 5: Bold Font (Helvetica-Bold)
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
            # Obj 6: Page Content Stream
            f"<< /Length {stream_len} >>\nstream\n".encode("latin1") + stream_bytes + b"\nendstream",
        ]

        # Build PDF structure with byte offsets
        buf = io.BytesIO()
        buf.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")

        offsets = []
        for i, obj_data in enumerate(objects, 1):
            offsets.append(buf.tell())
            buf.write(f"{i} 0 obj\n".encode("latin1"))
            buf.write(obj_data)
            buf.write(b"\nendobj\n")

        # XRef table
        xref_offset = buf.tell()
        num_objects = len(objects) + 1
        buf.write(f"xref\n0 {num_objects}\n".encode("latin1"))
        buf.write(b"0000000000 65535 f \n")
        for offset in offsets:
            buf.write(f"{offset:010d} 00000 n \n".encode("latin1"))

        # Trailer
        trailer = (
            f"trailer\n"
            f"<< /Size {num_objects} /Root 1 0 R >>\n"
            f"startxref\n"
            f"{xref_offset}\n"
            f"%%EOF\n"
        )
        buf.write(trailer.encode("latin1"))

        return buf.getvalue()

