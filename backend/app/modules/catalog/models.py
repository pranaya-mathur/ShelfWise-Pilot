import uuid
from typing import Any, Dict, List, Optional
from sqlalchemy import String, Integer, ForeignKey, JSON, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base, TimestampMixin


class Store(Base, TimestampMixin):
    """
    Store registry per Blueprint Section 08.
    Scoped to an organization. Represents a merchant channel (e.g. Shopify, CSV feed).
    """
    __tablename__ = "stores"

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
    platform: Mapped[str] = mapped_column(String(50), nullable=False, default="csv")
    external_store_id: Mapped[str] = mapped_column(String(255), nullable=False)
    encrypted_credentials_ref: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    sync_cursor: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # Relationships
    products: Mapped[List["Product"]] = relationship(
        "Product",
        back_populates="store",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Store id={self.id} org_id={self.org_id} platform='{self.platform}'>"


class CatalogImport(Base, TimestampMixin):
    """
    Catalog import job record per Blueprint Section 08.
    State transitions: CREATED -> UPLOADED -> VALIDATING -> NORMALIZING -> READY (or FAILED).
    """
    __tablename__ = "catalog_imports"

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
    store_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid,
        ForeignKey("stores.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source: Mapped[str] = mapped_column(String(100), nullable=False, default="file_upload")
    object_key: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    checksum: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)  # SHA-256
    field_mapping: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="CREATED")
    import_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_summary: Mapped[List[Dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=list,
    )

    def __repr__(self) -> str:
        return f"<CatalogImport id={self.id} status='{self.status}' version={self.import_version}>"


class Product(Base, TimestampMixin):
    """
    Master product entity per Blueprint Section 08.
    Internal UUID is primary key (SKU is NOT globally unique across tenants).
    """
    __tablename__ = "products"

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
    store_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid,
        ForeignKey("stores.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    external_product_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    sku: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    category: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    current_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True)

    # Relationships
    store: Mapped[Optional["Store"]] = relationship("Store", back_populates="products")
    versions: Mapped[List["ProductVersion"]] = relationship(
        "ProductVersion",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="desc(ProductVersion.version_seq)",
    )

    def __repr__(self) -> str:
        return f"<Product id={self.id} sku='{self.sku}' category='{self.category}'>"


class ProductVersion(Base, TimestampMixin):
    """
    Immutable product version snapshot per Blueprint Section 08.
    Stores raw canonical snapshot JSONB with SHA-256 checksum for cryptographic immutability.
    """
    __tablename__ = "product_versions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source_snapshot: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
    )
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)  # SHA-256
    origin: Mapped[str] = mapped_column(String(100), nullable=False, default="csv_import")

    # Relationships
    product: Mapped["Product"] = relationship("Product", back_populates="versions")
    suggestions: Mapped[List["Suggestion"]] = relationship(  # type: ignore[name-defined]
        "Suggestion",
        back_populates="product_version",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<ProductVersion id={self.id} product_id={self.product_id} seq={self.version_seq}>"
