import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, model_validator


class ShopifyConnectRequest(BaseModel):
    """
    Payload for initiating Shopify store connection via OAuth 2.0 or direct Admin API token.
    """
    shop_domain: str = Field(
        ...,
        description="Shopify store domain (e.g. 'my-store.myshopify.com')",
        examples=["demo-catalog-store.myshopify.com"],
    )
    access_token: Optional[str] = Field(
        default=None,
        description="Optional direct Admin API Access Token (e.g. 'shpat_...'). If omitted, OAuth 2.0 flow is used.",
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "shop_domain": "demo-acme-pilot.myshopify.com",
            }
        }
    }


class ShopifyConnectResponse(BaseModel):
    """
    OAuth authorization URL response.
    """
    store_id: uuid.UUID
    shop_domain: str
    authorization_url: str
    mock_mode: bool
    is_connected: bool


class ShopifySyncRequest(BaseModel):
    """
    Trigger payload for Shopify catalog read-sync.
    """
    store_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Target store UUID (defaults to active tenant's Shopify store)",
    )
    max_products: int = Field(
        default=50,
        ge=1,
        le=250,
        description="Maximum number of products to read in this sync batch",
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "max_products": 25,
            }
        }
    }


class ShopifySyncResponse(BaseModel):
    """
    Outcome of catalog read-sync operation.
    """
    status: str
    store_id: uuid.UUID
    products_synced: int
    new_versions_created: int
    unchanged_count: int
    cursor: Optional[str] = None
    message: Optional[str] = None
    new_products: Optional[int] = None
    updated_products: Optional[int] = None
    skipped_unchanged: Optional[int] = None
    skipped_quota: Optional[int] = None
    has_next_page: Optional[bool] = None
    end_cursor: Optional[str] = None


class PublishJobCreateRequest(BaseModel):
    """
    Payload for submitting an approved changeset to Shopify with preflight concurrency check.
    Supports either changeset_id or approved_changeset_id.
    """
    changeset_id: Optional[uuid.UUID] = Field(default=None, description="Target approved_changeset UUID")
    approved_changeset_id: Optional[uuid.UUID] = Field(default=None, description="Target approved_changeset UUID alias")
    store_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Target store UUID (defaults to active tenant's Shopify store)",
    )

    @model_validator(mode="after")
    def resolve_changeset_id(self):
        cid = self.changeset_id or self.approved_changeset_id
        if not cid:
            raise ValueError("Either changeset_id or approved_changeset_id is required")
        self.changeset_id = cid
        return self


class PublishJobResponse(BaseModel):
    """
    Status of the safe publishing job.
    """
    id: uuid.UUID
    org_id: uuid.UUID
    store_id: uuid.UUID
    approved_changeset_id: uuid.UUID
    status: str
    preflight_passed: bool
    published_fields: List[str]
    verified_live: bool
    error_message: Optional[str] = None
    created_at: datetime
    completed_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class ShopifyStoreStatusResponse(BaseModel):
    """
    Status overview of tenant's connected Shopify store.
    """
    store_id: uuid.UUID
    platform: str
    external_store_id: str
    is_connected: bool
    sync_cursor: Optional[str] = None
    total_products: int

