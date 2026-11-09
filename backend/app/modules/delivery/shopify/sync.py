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
    ) -> ShopifySyncResponse:
        """
        Executes catalog read-sync against Shopify GraphQL API.
        """
        # Resolve access token
        raw_token = decrypt_token(store.encrypted_credentials_ref or "")
        client = ShopifyClient(shop_domain=store.external_store_id, access_token=raw_token)

        # 1. Fetch products batch from Shopify
        raw_nodes, page_info = await client.fetch_products(
            first=max_products,
            after=store.sync_cursor,
        )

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
                new_products += 1

            else:
                # Existing product: check checksum of latest version
                latest_ver = sorted(product.versions, key=lambda v: v.version_seq, reverse=True)[0]
                if latest_ver.checksum == canonical_hash:
                    unchanged_count += 1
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
                    updated_products += 1

        # 2. Advance store sync cursor
        if page_info and page_info.get("endCursor"):
            store.sync_cursor = page_info.get("endCursor")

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
            cursor=store.sync_cursor,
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

        # Variant extraction (first variant)
        sku = ""
        price = "0.00"
        variants_edges = node.get("variants", {}).get("edges", [])
        if variants_edges:
            first_var = variants_edges[0].get("node", {})
            sku = first_var.get("sku", "").strip()
            price = str(first_var.get("price", "0.00"))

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
        }
        return snapshot

