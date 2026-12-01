#!/usr/bin/env python
"""Synthetic demo fixture for the ShelfWise commercial MVP.

EVERYTHING created here is SYNTHETIC and labelled as such (``Product.data_source == "synthetic_demo"``,
``ProductVersion.origin == "synthetic_demo"``, SKU prefix ``SYN-``, data-source names starting with
``SYNTHETIC``). It is written through the real ORM models/services into a real database schema; it is
never presented as merchant data and is never used outside demo/test/performance runs.

    cd backend && .venv/bin/python scripts/synthetic_demo.py --db sqlite+aiosqlite:///./synthetic_demo.db --products 120

Contents (defaults): 2 organizations, 3 data sources (+2 stores) for org A, 5 categories
(electronics/apparel/beauty/furniture/general), >= 100 products (multi-variant for apparel/furniture/
electronics, deliberately imperfect copy for audit signal) and a set of conflicting evidence rows.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

SYNTHETIC_LABEL = "SYNTHETIC DEMO DATA - not real merchant data"
DATA_SOURCE_TAG = "synthetic_demo"
CATEGORIES = ["Electronics", "Apparel", "Beauty", "Furniture", "General"]

_NOUNS = {
    "Electronics": ["Wireless Headphones", "Bluetooth Speaker", "USB-C Charger", "Smart Watch", "Action Camera", "Mechanical Keyboard"],
    "Apparel": ["Cotton T-Shirt", "Denim Jacket", "Running Shorts", "Wool Sweater", "Linen Shirt", "Fleece Hoodie"],
    "Beauty": ["Hydrating Face Serum", "Matte Lipstick", "Vitamin C Cleanser", "Mineral Sunscreen", "Argan Hair Oil", "Night Cream"],
    "Furniture": ["Oak Coffee Table", "Ergonomic Office Chair", "Bookshelf", "Standing Desk", "Velvet Sofa", "Bedside Table"],
    "General": ["Reusable Water Bottle", "Canvas Tote Bag", "Desk Organizer", "Scented Candle", "Notebook Set", "Travel Mug"],
}
_ATTRS = {
    "Electronics": lambda r: {"model": f"EL-{r.randint(100, 999)}", "battery_life": f"{r.choice([10, 20, 30, 40])} hours", "connectivity": "Bluetooth 5.3", "warranty": "2 years"},
    "Apparel": lambda r: {"material": r.choice(["Cotton", "Wool", "Linen", "Denim"]), "fit": r.choice(["Regular", "Slim", "Relaxed"]), "care": "Machine wash cold"},
    "Beauty": lambda r: {"volume": f"{r.choice([30, 50, 100])} ml", "skin_type": r.choice(["All", "Dry", "Oily"]), "ingredients": "Aqua, Glycerin, Tocopherol"},
    "Furniture": lambda r: {"material": r.choice(["Oak", "Walnut", "Steel", "Velvet"]), "dimensions": f"{r.randint(60, 180)} x {r.randint(40, 90)} x {r.randint(40, 120)} cm", "assembly": "Required"},
    "General": lambda r: {"material": r.choice(["Stainless steel", "Cotton canvas", "Recycled paper"]), "capacity": f"{r.choice([350, 500, 750])} ml"},
}
_COLORS = ["Black", "White", "Navy", "Olive"]
_SIZES = ["S", "M", "L"]


def _variants(cat: str, sku: str, price: float, r: random.Random) -> List[Dict[str, Any]]:
    if cat == "Apparel":
        return [
            {"sku": f"{sku}-{c[:2].upper()}-{s}", "price": f"{price:.2f}", "option_values": {"Color": c, "Size": s}, "availability": "available", "inventory_quantity": r.randint(0, 40)}
            for c in _COLORS[:2] for s in _SIZES
        ]
    if cat == "Furniture":
        return [{"sku": f"{sku}-{c[:2].upper()}", "price": f"{price + i * 20:.2f}", "option_values": {"Finish": c}, "availability": "available"} for i, c in enumerate(["Natural", "Dark"])]
    if cat == "Electronics":
        return [{"sku": f"{sku}-{c[:2].upper()}", "price": f"{price:.2f}", "option_values": {"Color": c}, "availability": "available", "barcode": "4006381333931" if i == 0 else None} for i, c in enumerate(_COLORS[:2])]
    return [{"sku": f"{sku}-STD", "price": f"{price:.2f}", "option_values": {"Title": "Default"}, "availability": "available"}]


def synthetic_snapshot(idx: int, cat: str, r: random.Random) -> Dict[str, Any]:
    noun = _NOUNS[cat][idx % len(_NOUNS[cat])]
    sku = f"SYN-{cat[:3].upper()}-{idx:05d}"
    brand = f"Synthetic{cat[:4]}Co"
    price = round(r.uniform(9, 399), 2)
    attrs = _ATTRS[cat](r)
    title = f"{brand} {noun} {attrs.get('model', '')}".strip()
    desc = (
        f"The {noun.lower()} from {brand} is designed for everyday use. "
        f"It features {', '.join(f'{k.replace(chr(95), chr(32))} {v}' for k, v in list(attrs.items())[:3])}. "
        "Built with dependable construction and easy care. Ships ready to use."
    )
    snap: Dict[str, Any] = {
        "sku": sku, "title": title, "description": desc, "brand": brand, "category": cat, "price": f"{price:.2f}",
        "images": [f"https://synthetic.example/img/{sku}-{n}.jpg" for n in range(1, r.randint(2, 4))],
        "tags": [cat.lower(), noun.split()[0].lower()],
        "attributes": attrs, "variants": _variants(cat, sku, price, r),
    }
    # deliberate defects -> realistic audit signal (deterministic by index)
    if idx % 9 == 0:
        snap["description"] = ""
    elif idx % 7 == 0:
        snap["title"] = noun.split()[0]
    elif idx % 11 == 0:
        snap["description"] = "Best ever! 100% guaranteed miracle results."
    if idx % 13 == 0:
        snap["images"] = []
    return snap


async def create_schema(engine) -> None:
    from app.core.database import Base
    import app.main  # noqa: F401  (imports every model module)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def build_fixture(
    session_factory,
    *,
    products_org_a: int = 120,
    products_org_b: int = 12,
    conflicts: int = 8,
    seed: int = 7,
) -> Dict[str, Any]:
    """Create the synthetic fixture. Returns ids + counts (never raises on re-run: uses fresh uuids)."""
    from sqlalchemy import select

    from app.modules.acquisition.models import DataSource
    from app.modules.catalog.models import Product, ProductVersion, Store
    from app.modules.catalog.product_workspace import upsert_variants_from_snapshot
    from app.modules.identity.models import Organization
    from app.modules.knowledge.evidence import add_evidence
    from app.modules.review.invariants import ChangeSetInvariantEngine

    r = random.Random(seed)
    out: Dict[str, Any] = {"label": SYNTHETIC_LABEL, "orgs": {}, "seed": seed}
    async with session_factory() as db:
        orgs = {}
        for key, name, n in (("A", "SYNTHETIC Demo Org A", products_org_a), ("B", "SYNTHETIC Demo Org B", products_org_b)):
            org = Organization(id=uuid.uuid4(), name=name, status="active", plan="enterprise", quotas={"monthly_sku_quota": 1_000_000})
            db.add(org)
            orgs[key] = (org, n)
        await db.flush()

        store_ids: Dict[str, List[uuid.UUID]] = {"A": [], "B": []}
        data_source_ids: List[uuid.UUID] = []
        for key, (org, _) in orgs.items():
            platforms = ["csv", "shopify"] if key == "A" else ["csv"]
            for platform in platforms:
                st = Store(id=uuid.uuid4(), org_id=org.id, platform=platform, external_store_id=f"synthetic-{key.lower()}-{platform}.example", encrypted_credentials_ref="mock_token")
                db.add(st)
                store_ids[key].append(st.id)
        await db.flush()
        org_a = orgs["A"][0]
        for name, stype, seed_url, sid in (
            ("SYNTHETIC: CSV feed", "csv", None, store_ids["A"][0]),
            ("SYNTHETIC: website crawl", "website", "https://synthetic.example", store_ids["A"][0]),
            ("SYNTHETIC: Shopify sandbox", "shopify", None, store_ids["A"][1]),
        ):
            ds = DataSource(id=uuid.uuid4(), org_id=org_a.id, store_id=sid, source_type=stype, name=name, seed_url=seed_url, config={"synthetic": True}, enabled=False)
            db.add(ds)
            data_source_ids.append(ds.id)
        await db.flush()

        product_ids: Dict[str, List[uuid.UUID]] = {"A": [], "B": []}
        by_category: Dict[str, int] = {c: 0 for c in CATEGORIES}
        variant_total = 0
        for key, (org, n) in orgs.items():
            for i in range(n):
                cat = CATEGORIES[i % len(CATEGORIES)]
                snap = synthetic_snapshot(i, cat, r)
                store_id = store_ids[key][0]
                prod = Product(
                    id=uuid.uuid4(), org_id=org.id, store_id=store_id, sku=snap["sku"], category=cat, brand=snap["brand"],
                    data_source=DATA_SOURCE_TAG,
                )
                db.add(prod)
                await db.flush()
                ver = ProductVersion(
                    id=uuid.uuid4(), product_id=prod.id, version_seq=1, source_snapshot=snap,
                    checksum=ChangeSetInvariantEngine.compute_canonical_hash(snap), origin=DATA_SOURCE_TAG,
                )
                db.add(ver)
                await db.flush()
                prod.current_version_id = ver.id
                await upsert_variants_from_snapshot(db, org_id=org.id, product=prod, variants_data=snap["variants"])
                variant_total += len(snap["variants"])
                product_ids[key].append(prod.id)
                if key == "A":
                    by_category[cat] += 1
            await db.flush()
        await db.commit()

        # conflicting evidence on org A products: evidence that contradicts the stored snapshot
        conflict_ids: List[str] = []
        for pid in product_ids["A"][:conflicts]:
            ver = (await db.execute(select(ProductVersion).where(ProductVersion.product_id == pid))).scalars().first()
            attrs = (ver.source_snapshot.get("attributes") or {})
            if not attrs:
                continue
            attr, val = next(iter(attrs.items()))
            ev = await add_evidence(
                db, org_id=orgs["A"][0].id, product_id=pid, attribute=attr, value=f"{val} (contradicting synthetic datasheet)",
                source_type="merchant_note", source_ref="SYNTHETIC datasheet", created_by="synthetic_demo",
            )
            conflict_ids.append(str(ev["id"]))

    out["orgs"] = {
        "A": {"org_id": orgs["A"][0].id, "name": orgs["A"][0].name, "store_ids": store_ids["A"], "product_ids": product_ids["A"]},
        "B": {"org_id": orgs["B"][0].id, "name": orgs["B"][0].name, "store_ids": store_ids["B"], "product_ids": product_ids["B"]},
    }
    out["data_source_ids"] = data_source_ids
    out["counts"] = {
        "organizations": 2, "data_sources": len(data_source_ids), "categories": len(CATEGORIES),
        "products_org_a": len(product_ids["A"]), "products_org_b": len(product_ids["B"]),
        "variants": variant_total, "conflicting_evidence_rows": len(conflict_ids), "products_by_category_org_a": by_category,
    }
    return out


async def _main(db_url: str, products: int) -> None:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    engine = create_async_engine(db_url)
    await create_schema(engine)
    sf = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    res = await build_fixture(sf, products_org_a=products)
    print(json.dumps(res["counts"], indent=2))
    print(SYNTHETIC_LABEL)
    await engine.dispose()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="sqlite+aiosqlite:///./synthetic_demo.db")
    ap.add_argument("--products", type=int, default=120)
    a = ap.parse_args()
    asyncio.run(_main(a.db, a.products))
