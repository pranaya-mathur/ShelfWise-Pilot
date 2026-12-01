import re
import uuid
from typing import Any, Dict, List, Optional
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.catalog.models import Store, Product, ProductVersion
from app.modules.review.invariants import ChangeSetInvariantEngine
from app.modules.delivery.shopify.client import ShopifyClient
from app.modules.delivery.shopify.crypto import decrypt_token
from app.modules.delivery.shopify.schemas import ShopifySyncResponse


class ShopifySyncEngine:
    """
    Step 7.2: Shopify Catalog Read-Sync Engine per Blueprint Section 04 & 09.
    Fetches catalog via GraphQL Admin API, normalizes attributes, and creates
    immutable version snapshots with cryptographic SHA-256 checksums.
    """

    @classmethod
    async def sync_store_catalog(
        cls,
        db: AsyncSession,
        store: Store,
        max_products: int = 50,
        after_cursor: Optional[str] = None,
        updated_since: Optional[str] = None,
        manage_cursor: bool = True,
    ) -> ShopifySyncResponse:
        """
        Executes catalog read-sync against Shopify GraphQL API (one page).

        ``after_cursor`` overrides the stored cursor (full/incremental orchestration, SW-020).
        With ``manage_cursor`` (legacy single-click behaviour) the store cursor advances to the page end and is
        reset to ``None`` once Shopify reports ``hasNextPage=false`` (pagination completion), so the next
        click starts a fresh pass instead of resuming past the last page. Orchestrated syncs pass
        ``manage_cursor=False`` and checkpoint the cursor themselves.
        """
        # Resolve access token
        raw_token = decrypt_token(store.encrypted_credentials_ref or "")
        client = ShopifyClient(shop_domain=store.external_store_id, access_token=raw_token)

        # 1. Fetch products batch from Shopify
        fetch_kwargs: Dict[str, Any] = {
            "first": max_products,
            "after": after_cursor if after_cursor is not None else (store.sync_cursor if manage_cursor else None),
        }
        if updated_since:
            fetch_kwargs["updated_since"] = updated_since
        raw_nodes, page_info = await client.fetch_products(**fetch_kwargs)

        new_products = 0
        updated_products = 0
        unchanged_count = 0
        skipped_quota = 0

        for node in raw_nodes:
            external_id = str(node.get("id"))
            snapshot = cls.normalize_shopify_product(node)
            canonical_hash = ChangeSetInvariantEngine.compute_canonical_hash(snapshot)

            # Query existing product
            prod_stmt = (
                select(Product)
                .where(
                    and_(
                        Product.store_id == store.id,
                        Product.external_product_id == external_id,
                    )
                )
                .options(selectinload(Product.versions))
            )
            prod_res = await db.execute(prod_stmt)
            product = prod_res.scalars().first()

            sku = snapshot.get("sku") or f"SHOPIFY-{external_id.split('/')[-1]}"
            category = snapshot.get("category") or "General"

            if not product:
                from app.modules.identity.quotas import remaining_sku_slots

                slots = await remaining_sku_slots(db, store.org_id)
                if slots <= 0:
                    skipped_quota += 1
                    continue

                # Create Master Product
                product = Product(
                    org_id=store.org_id,
                    store_id=store.id,
                    external_product_id=external_id,
                    sku=sku,
                    category=category,
                )
                db.add(product)
                await db.flush()

                # Create Initial Immutable Version (Seq 1)
                v1 = ProductVersion(
                    product_id=product.id,
                    version_seq=1,
                    source_snapshot=snapshot,
                    checksum=canonical_hash,
                    origin="shopify_sync",
                )
                db.add(v1)
                await db.flush()
                product.current_version_id = v1.id
                product.brand = snapshot.get("brand")
                product.data_source = "shopify"
                from datetime import datetime, timezone
                product.last_synced_at = datetime.now(timezone.utc)
                new_products += 1
                from app.modules.catalog.product_workspace import upsert_variants_from_snapshot

                await upsert_variants_from_snapshot(
                    db,
                    org_id=store.org_id,
                    product=product,
                    variants_data=snapshot.get("variants") or [],
                )

            else:
                # Existing product: check checksum of latest version
                latest_ver = sorted(product.versions, key=lambda v: v.version_seq, reverse=True)[0]
                if latest_ver.checksum == canonical_hash:
                    unchanged_count += 1
                    from app.modules.catalog.product_workspace import upsert_variants_from_snapshot

                    await upsert_variants_from_snapshot(
                        db,
                        org_id=store.org_id,
                        product=product,
                        variants_data=snapshot.get("variants") or [],
                    )
                else:
                    # New version: merchant edited product on Shopify
                    new_seq = latest_ver.version_seq + 1
                    next_ver = ProductVersion(
                        product_id=product.id,
                        version_seq=new_seq,
                        source_snapshot=snapshot,
                        checksum=canonical_hash,
                        origin="shopify_sync",
                    )
                    db.add(next_ver)
                    await db.flush()
                    product.current_version_id = next_ver.id
                    product.category = category
                    product.sku = sku
                    product.brand = snapshot.get("brand")
                    product.data_source = "shopify"
                    from datetime import datetime, timezone
                    product.last_synced_at = datetime.now(timezone.utc)
                    updated_products += 1
                    from app.modules.catalog.product_workspace import upsert_variants_from_snapshot

                    await upsert_variants_from_snapshot(
                        db,
                        org_id=store.org_id,
                        product=product,
                        variants_data=snapshot.get("variants") or [],
                    )

        # 2. Advance store sync cursor (complete pagination lifecycle when hasNextPage)
        has_next = bool((page_info or {}).get("hasNextPage"))
        end_cursor = (page_info or {}).get("endCursor")
        if manage_cursor:
            if has_next and end_cursor:
                store.sync_cursor = end_cursor
            elif not has_next:
                store.sync_cursor = None  # pagination complete: next pass starts from the beginning

        await db.commit()

        new_versions_count = new_products + updated_products
        imported = new_versions_count + unchanged_count
        message = (
            f"Fetched {len(raw_nodes)} products from Shopify: "
            f"{new_products} new, {updated_products} updated, "
            f"{unchanged_count} unchanged"
        )
        if skipped_quota:
            message += f", {skipped_quota} skipped (SKU quota exceeded)"
        message += "."

        return ShopifySyncResponse(
            status="COMPLETED",
            store_id=store.id,
            products_synced=imported,
            new_versions_created=new_versions_count,
            unchanged_count=unchanged_count,
            cursor=end_cursor if end_cursor else store.sync_cursor,
            has_next_page=has_next,
            end_cursor=end_cursor,
            message=message,
            new_products=new_products,
            updated_products=updated_products,
            skipped_unchanged=unchanged_count,
            skipped_quota=skipped_quota,
        )

    @classmethod
    def normalize_shopify_product(cls, node: Dict[str, Any]) -> Dict[str, Any]:
        """
        Normalizes Shopify GraphQL node into standard source_snapshot dictionary.
        Strips HTML tags from descriptions and extracts variant SKU & pricing.
        """
        title = node.get("title", "").strip()
        raw_desc = node.get("descriptionHtml") or node.get("description") or ""
        clean_desc = re.sub(r"<[^>]+>", " ", raw_desc)
        clean_desc = " ".join(clean_desc.split())

        vendor = node.get("vendor", "").strip()
        product_type = node.get("productType", "").strip()

        # SW-019: extract ALL variants (not first-only)
        sku = ""
        price = None
        variants_list: List[Dict[str, Any]] = []
        variants_edges = node.get("variants", {}).get("edges", [])
        for edge in variants_edges:
            var = edge.get("node", {}) or {}
            selected = var.get("selectedOptions") or []
            option_values = {
                str(o.get("name")): str(o.get("value"))
                for o in selected
                if o.get("name") is not None
            }
            variants_list.append(
                {
                    "external_variant_id": var.get("id"),
                    "sku": (var.get("sku") or "").strip() or None,
                    "barcode": var.get("barcode"),
                    "title": var.get("title"),
                    "price": str(var["price"]) if var.get("price") is not None else None,
                    "compare_at_price": str(var["compareAtPrice"])
                    if var.get("compareAtPrice") is not None
                    else None,
                    "option_values": option_values,
                    "availability": "available"
                    if var.get("availableForSale") is True
                    else ("unavailable" if var.get("availableForSale") is False else None),
                    "inventory_quantity": var.get("inventoryQuantity")
                    if "inventoryQuantity" in var
                    else None,
                    "image_url": (var.get("image") or {}).get("url")
                    if isinstance(var.get("image"), dict)
                    else None,
                }
            )
        if variants_list:
            sku = (variants_list[0].get("sku") or "") or ""
            price = variants_list[0].get("price")

        # Image extraction
        images = []
        image_edges = node.get("images", {}).get("edges", [])
        for img in image_edges:
            url = img.get("node", {}).get("url")
            if url:
                images.append(url)

        snapshot: Dict[str, Any] = {
            "title": title,
            "description": clean_desc,
            "brand": vendor or "Generic",
            "category": product_type or "General",
            "sku": sku or f"SP-{node.get('id', '').split('/')[-1]}",
            "price": price,
            "images": images,
            "external_id": node.get("id"),
            "variants": variants_list,
            "tags": node.get("tags") or [],
        }
        return snapshot

