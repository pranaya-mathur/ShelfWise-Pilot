import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import String, Integer, ForeignKey, JSON, Uuid, DateTime, UniqueConstraint, Boolean, Float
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
    encrypted_credentials_ref: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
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
    Catalog import job record per Blueprint Section 08 & Solution Extension v1.1.
    State transitions: CREATED -> UPLOADED -> VALIDATING -> NORMALIZING -> READY (or FAILED).
    Supports sources: 'file_upload', 'PRODUCT_URL', 'BULK_URL', 'shopify'.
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
    # SW-004: atomic job claiming / abandoned-lease recovery
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    claim_owner: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # AUD-002: fencing token (fresh per claim) + monotonically increasing generation.
    # Result writes are only committed while claim_owner + lease_token still match.
    lease_token: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    lease_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    # Relationships
    url_items: Mapped[List["URLImportItem"]] = relationship(
        "URLImportItem",
        back_populates="catalog_import",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<CatalogImport id={self.id} status='{self.status}' version={self.import_version}>"


class Product(Base, TimestampMixin):
    """
    Master product entity per Blueprint Section 08.
    Internal UUID is primary key. SKU uniqueness is scoped to (org_id, store_id)
    — identical SKUs across different stores remain independent (SW-006).
    """
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("org_id", "store_id", "sku", name="uq_products_org_store_sku"),
        UniqueConstraint(
            "store_id",
            "external_product_id",
            name="uq_products_store_external_id",
        ),
    )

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

    # SW-018 denormalized workspace fields (updated by audit / sync; never fabricated)
    brand: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    data_source: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    optimization_status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="NONE", server_default="NONE"
    )
    latest_quality_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    latest_issue_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_audited_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    primary_image_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")

    # Relationships
    store: Mapped[Optional["Store"]] = relationship("Store", back_populates="products")
    versions: Mapped[List["ProductVersion"]] = relationship(
        "ProductVersion",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="desc(ProductVersion.version_seq)",
    )
    variants: Mapped[List["ProductVariant"]] = relationship(
        "ProductVariant",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductVariant.position",
    )

    def __repr__(self) -> str:
        return f"<Product id={self.id} sku='{self.sku}' category='{self.category}'>"


class ProductVariant(Base, TimestampMixin):
    """
    Variant-level product intelligence (SW-019).
    Missing inventory/availability is stored as NULL — never coerced to zero/out-of-stock.
    """

    __tablename__ = "product_variants"
    __table_args__ = (
        UniqueConstraint("product_id", "sku", name="uq_variants_product_sku"),
        UniqueConstraint(
            "store_id",
            "external_variant_id",
            name="uq_variants_store_external_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    store_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("stores.id", ondelete="SET NULL"), nullable=True, index=True
    )
    external_variant_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    sku: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    barcode: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    title: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    option_values: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    size: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    color: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    material: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    price: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    compare_at_price: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    currency: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    availability: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    inventory_quantity: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    image_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    attributes: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    source_refs: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    checksum: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    product: Mapped["Product"] = relationship("Product", back_populates="variants")


class ProductVersion(Base, TimestampMixin):
    """
    Immutable product version snapshot per Blueprint Section 08 & Solution Extension v1.1.
    Stores raw canonical snapshot JSONB with SHA-256 checksum for cryptographic immutability,
    source URL provenance, and extraction metadata.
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

    # Extension v1.1 Fields: URL Source & Provenance
    source_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    fetched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    extractor_version: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    field_provenance: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=True,
    )

    # Relationships
    product: Mapped["Product"] = relationship("Product", back_populates="versions")
    suggestions: Mapped[List["Suggestion"]] = relationship(  # type: ignore[name-defined]
        "Suggestion",
        back_populates="product_version",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<ProductVersion id={self.id} product_id={self.product_id} seq={self.version_seq}>"


class URLImportItem(Base, TimestampMixin):
    """
    URL Import Item model per Solution Extension v1.1 Section 06.
    Tracks granular per-URL status, warnings, and audit linkages for partial batch resilience.
    """
    __tablename__ = "url_import_items"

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
    import_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("catalog_imports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    normalized_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    item_status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="QUEUED"
    )  # QUEUED, FETCHING, PARSING, NORMALIZED, AUDITED, FAILED
    product_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid,
        ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
    )
    product_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid,
        ForeignKey("product_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    audit_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid,
        ForeignKey("audit_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    error_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    warnings: Mapped[List[str]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=list,
    )
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=True,
    )

    # Relationships
    catalog_import: Mapped["CatalogImport"] = relationship(
        "CatalogImport", back_populates="url_items"
    )
    product: Mapped[Optional["Product"]] = relationship("Product")
    product_version: Mapped[Optional["ProductVersion"]] = relationship("ProductVersion")

    def __repr__(self) -> str:
        return f"<URLImportItem id={self.id} status='{self.item_status}' url='{self.normalized_url[:30]}'>"
