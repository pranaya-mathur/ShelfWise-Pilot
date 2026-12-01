import uuid
from typing import Any, Dict, List, Optional
from sqlalchemy import String, Integer, Float, ForeignKey, JSON, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base, TimestampMixin


class AuditRun(Base, TimestampMixin):
    """
    Audit Run entity per Blueprint Section 06 & 08.
    Represents an execution of the deterministic rules engine across a tenant's catalog.
    Pinned to a specific rule_set_version.
    """
    __tablename__ = "audit_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    rule_set_version: Mapped[str] = mapped_column(String(50), nullable=False, default="v1.0.0")
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="COMPLETED")
    summary_scores: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )

    # Relationships
    results: Mapped[List["AuditResult"]] = relationship(
        "AuditResult",
        back_populates="audit_run",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<AuditRun id={self.id} org_id={self.org_id} rule_set='{self.rule_set_version}' status='{self.status}'>"


class AuditResult(Base, TimestampMixin):
    """
    Per-product deterministic audit result.
    Links an audit run to an immutable product_version_id with mathematically computed score.
    """
    __tablename__ = "audit_results"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )
    audit_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("audit_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("product_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dimension_scores: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )

    # SW-021/022: coverage metrics + resolved category pack (None for legacy v1 rows)
    pack: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    coverage: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=True,
    )

    # Relationships
    audit_run: Mapped["AuditRun"] = relationship("AuditRun", back_populates="results")
    issues: Mapped[List["Issue"]] = relationship(
        "Issue",
        back_populates="audit_result",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<AuditResult id={self.id} run_id={self.audit_run_id} score={self.score}>"


class Issue(Base, TimestampMixin):
    """
    Field-level issue diagnostic evidence per Blueprint Section 06 & 08.
    Pinpoints rule failure, severity, field path, and specific evidence extracted from snapshot.
    """
    __tablename__ = "issues"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )
    audit_result_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("audit_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    rule_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    field_path: Mapped[str] = mapped_column(String(255), nullable=False)
    severity: Mapped[str] = mapped_column(String(50), nullable=False, default="WARNING")  # CRITICAL, WARNING, INFO
    evidence: Mapped[str] = mapped_column(String(500), nullable=False)
    message: Mapped[str] = mapped_column(String(500), nullable=False)

    # Relationships
    audit_result: Mapped["AuditResult"] = relationship("AuditResult", back_populates="issues")

    def __repr__(self) -> str:
        return f"<Issue id={self.id} rule='{self.rule_id}' field='{self.field_path}' severity='{self.severity}'>"

