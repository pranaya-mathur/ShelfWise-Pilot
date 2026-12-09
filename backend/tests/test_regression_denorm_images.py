import asyncio
from types import SimpleNamespace

from app.modules.catalog.product_workspace import refresh_product_denorm_from_snapshot


def test_refresh_denorm_with_empty_image_list():
    product = SimpleNamespace(brand=None, primary_image_url=None)
    asyncio.run(refresh_product_denorm_from_snapshot(product, {"brand": "Acme", "images": [], "image": "x.jpg"}))
    assert product.brand == "Acme"
    assert product.primary_image_url == "x.jpg"
