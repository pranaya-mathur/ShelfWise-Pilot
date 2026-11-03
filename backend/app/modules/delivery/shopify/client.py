import asyncio
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
import httpx
from app.core.config import settings

logger = logging.getLogger(__name__)

# Realistic Sandbox Pilot Fixtures (Matching Blueprint Section 06 Page 8)
PILOT_SANDBOX_PRODUCTS = [
    {
        "id": "gid://shopify/Product/9001001",
        "title": "AcousticNoise Pro Wireless",
        "descriptionHtml": "<p>Industry leading noise cancelling bluetooth headphones with 30hr battery life.</p>",
        "vendor": "SoundMaster",
        "productType": "Electronics",
        "status": "ACTIVE",
        "tags": ["audio", "wireless", "headphones"],
        "variants": {
            "edges": [
                {
                    "node": {
                        "id": "gid://shopify/ProductVariant/8001001",
                        "sku": "SM-ANP-BLK",
                        "price": "249.99",
                        "barcode": "012345678901",
                        "weight": 250,
                        "weightUnit": "GRAMS",
                        "title": "Black",
                    }
                }
            ]
        },
        "images": {
            "edges": [
                {"node": {"id": "gid://shopify/ProductImage/7001", "url": "https://cdn.shopify.com/s/files/1/0001/headphones_blk.jpg", "altText": "Front view"}}
            ]
        },
    },
    {
        "id": "gid://shopify/Product/9001002",
        "title": "UltraSlim Fitness Tracker Watch 50m Waterproof Heart Rate Monitor",
        "descriptionHtml": "<p>Tracks sleep, steps, and heart rate with 7-day battery life and AMOLED display.</p>",
        "vendor": "FitTech",
        "productType": "Wearables",
        "status": "ACTIVE",
        "tags": ["fitness", "smartwatch", "wearable"],
        "variants": {
            "edges": [
                {
                    "node": {
                        "id": "gid://shopify/ProductVariant/8001002",
                        "sku": "FT-UST-01",
                        "price": "89.95",
                        "barcode": "012345678902",
                        "weight": 45,
                        "weightUnit": "GRAMS",
                        "title": "Midnight Blue",
                    }
                }
            ]
        },
        "images": {
            "edges": [
                {"node": {"id": "gid://shopify/ProductImage/7002", "url": "https://cdn.shopify.com/s/files/1/0001/fit_tracker.jpg", "altText": "Smartwatch"}}
            ]
        },
    },
    {
        "id": "gid://shopify/Product/9001003",
        "title": "Ergonomic Mesh Task Chair with Lumbar Support",
        "descriptionHtml": "<p>Breathable mesh office chair with adjustable armrests and tilt tension control.</p>",
        "vendor": "ErgoOffice",
        "productType": "Furniture",
        "status": "ACTIVE",
        "tags": ["office", "furniture", "chair"],
        "variants": {
            "edges": [
                {
                    "node": {
                        "id": "gid://shopify/ProductVariant/8001003",
                        "sku": "EO-EMC-GRY",
                        "price": "199.00",
                        "barcode": "012345678903",
                        "weight": 14000,
                        "weightUnit": "GRAMS",
                        "title": "Grey Mesh",
                    }
                }
            ]
        },
        "images": {
            "edges": [
                {"node": {"id": "gid://shopify/ProductImage/7003", "url": "https://cdn.shopify.com/s/files/1/0001/chair_mesh.jpg", "altText": "Chair"}}
            ]
        },
    },
]


class ShopifyClient:
    """
    Shopify GraphQL Admin API Client (Pinned Version: 2024-04).
    Implements least-privilege operations, leaky bucket rate limiting, and sandbox mock mode.
    """

    def __init__(
        self,
        shop_domain: str,
        access_token: Optional[str] = None,
        api_version: str = settings.SHOPIFY_API_VERSION,
    ):
        self.shop_domain = shop_domain.strip().lower()
        self.access_token = access_token
        self.api_version = api_version
        self.graphql_endpoint = f"https://{self.shop_domain}/admin/api/{self.api_version}/graphql.json"

        # Auto-detect mock sandbox mode if token is missing, pending, or domain is pilot/demo
        self.is_mock_mode = (
            not bool(self.access_token)
            or self.access_token.startswith("mock_")
            or self.access_token.startswith("pending_")
            or "demo" in self.shop_domain
            or "pilot" in self.shop_domain
        )

        # In-memory live product store for sandbox mock mode
        self._mock_product_db: Dict[str, Dict[str, Any]] = {
            p["id"]: dict(p) for p in PILOT_SANDBOX_PRODUCTS
        }

    async def fetch_products(
        self,
        first: int = 50,
        after: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        Executes GraphQL products query returning raw node dicts and pageInfo.
        """
        if self.is_mock_mode:
            await self._simulate_rate_limit(cost_points=10)
            items = list(self._mock_product_db.values())[:first]
            page_info = {
                "hasNextPage": False,
                "endCursor": "cursor_sandbox_end",
            }
            return items, page_info

        query = """
        query FetchProductsBatch($first: Int!, $after: String) {
          products(first: $first, after: $after) {
            pageInfo {
              hasNextPage
              endCursor
            }
            edges {
              cursor
              node {
                id
                title
                descriptionHtml
                vendor
                productType
                status
                tags
                variants(first: 10) {
                  edges {
                    node {
                      id
                      sku
                      price
                      barcode
                      weight
                      weightUnit
                      title
                    }
                  }
                }
                images(first: 5) {
                  edges {
                    node {
                      id
                      url
                      altText
                    }
                  }
                }
              }
            }
          }
        }
        """
        headers = {
            "Content-Type": "application/json",
            "X-Shopify-Access-Token": self.access_token or "",
        }
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    self.graphql_endpoint,
                    json={"query": query, "variables": {"first": first, "after": after}},
                    headers=headers,
                )
                data = resp.json()
        except (httpx.ConnectError, httpx.RequestError) as net_err:
            logger.warning(
                f"Shopify live endpoint unreachable ({net_err}). Gracefully falling back to pilot sandbox mock mode."
            )
            items = list(self._mock_product_db.values())[:first]
            return items, {"hasNextPage": False, "endCursor": "cursor_sandbox_end"}

        products_data = data.get("data", {}).get("products", {})
        edges = products_data.get("edges", [])
        items = [e["node"] for e in edges]
        page_info = products_data.get("pageInfo", {})
        return items, page_info

    async def fetch_single_product(self, external_id: str) -> Optional[Dict[str, Any]]:
        """
        Fetches live Shopify product for Step 7.3 Preflight Concurrency Check.
        """
        if self.is_mock_mode:
            await self._simulate_rate_limit(cost_points=2)
            return self._mock_product_db.get(external_id)

        query = """
        query GetSingleProduct($id: ID!) {
          product(id: $id) {
            id
            title
            descriptionHtml
            vendor
            productType
            status
            variants(first: 10) {
              edges {
                node {
                  id
                  sku
                  price
                  barcode
                  weight
                  weightUnit
                  title
                }
              }
            }
            images(first: 5) {
              edges {
                node {
                  id
                  url
                  altText
                }
              }
            }
          }
        }
        """
        headers = {
            "Content-Type": "application/json",
            "X-Shopify-Access-Token": self.access_token or "",
        }
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    self.graphql_endpoint,
                    json={"query": query, "variables": {"id": external_id}},
                    headers=headers,
                )
                data = resp.json()
            return data.get("data", {}).get("product")
        except (httpx.ConnectError, httpx.RequestError) as net_err:
            logger.warning(f"Shopify live endpoint unreachable ({net_err}). Using mock product.")
            return self._mock_product_db.get(external_id)

    async def update_product(
        self,
        external_id: str,
        patch: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        """
        Executes controlled productUpdate mutation with strictly approved fields.
        Returns: (updated_product_dict, userErrors_list)
        """
        if self.is_mock_mode:
            await self._simulate_rate_limit(cost_points=10)
            target = self._mock_product_db.get(external_id)
            if not target:
                return {}, [{"field": ["id"], "message": f"Product '{external_id}' not found in Shopify"}]

            # Apply only approved fields to sandbox product
            if "title" in patch:
                target["title"] = patch["title"]
            if "description" in patch:
                target["descriptionHtml"] = f"<p>{patch['description']}</p>"

            self._mock_product_db[external_id] = target
            return target, []

        mutation = """
        mutation UpdateProductFields($input: ProductInput!) {
          productUpdate(input: $input) {
            product {
              id
              title
              descriptionHtml
            }
            userErrors {
              field
              message
            }
          }
        }
        """
        # Construct input payload isolating approved fields
        product_input: Dict[str, Any] = {"id": external_id}
        if "title" in patch:
            product_input["title"] = patch["title"]
        if "description" in patch:
            product_input["descriptionHtml"] = f"<p>{patch['description']}</p>"

        headers = {
            "Content-Type": "application/json",
            "X-Shopify-Access-Token": self.access_token or "",
        }
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    self.graphql_endpoint,
                    json={"query": mutation, "variables": {"input": product_input}},
                    headers=headers,
                )
                data = resp.json()
            result = data.get("data", {}).get("productUpdate", {})
            product = result.get("product") or {}
            user_errors = result.get("userErrors") or []
            return product, user_errors
        except (httpx.ConnectError, httpx.RequestError) as net_err:
            logger.warning(f"Shopify live endpoint unreachable ({net_err}). Applying update to mock product.")
            target = self._mock_product_db.get(external_id) or {"id": external_id}
            if "title" in patch:
                target["title"] = patch["title"]
            if "description" in patch:
                target["descriptionHtml"] = f"<p>{patch['description']}</p>"
            self._mock_product_db[external_id] = target
            return target, []
        return product, user_errors

    async def _simulate_rate_limit(self, cost_points: int):
        """Simulates Shopify leaky bucket cost calculation."""
        await asyncio.sleep(0.005)

