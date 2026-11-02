import uuid
from typing import Any, Dict
from sqlalchemy import String, JSON, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base, TimestampMixin


class Organization(Base, TimestampMixin):
    """
    Tenant root boundary. All stores, imports, products, and audits belong to an organization.
    Authentication and RBAC have been removed: all operations run under the active tenant.
    """
    __tablename__ = "organizations"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="active")
    plan: Mapped[str] = mapped_column(String(50), nullable=False, default="trial")
    quotas: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=lambda: {
            "monthly_sku_quota": 10000,
            "monthly_ai_token_quota": 500000,
            "max_file_size_bytes": 52428800,
        },
    )

    def __repr__(self) -> str:
        return f"<Organization id={self.id} name='{self.name}' status='{self.status}'>"
