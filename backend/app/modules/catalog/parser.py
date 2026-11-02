import csv
import io
import json
import logging
from typing import Any, BinaryIO, Dict, Generator, List, Optional, Tuple
from pydantic import BaseModel

logger = logging.getLogger("parser")

STANDARD_COLUMN_ALIASES = {
    "sku": ["sku", "item_sku", "product_sku", "variant_sku", "item_number", "id", "product_id"],
    "title": ["title", "product_title", "name", "product_name", "item_name"],
    "description": ["description", "product_description", "product_details", "body_html", "details", "desc"],
    "category": ["category", "product_type", "type", "department", "taxonomy"],
    "brand": ["brand", "manufacturer", "vendor", "make"],
    "model": ["model", "model_number", "model_name"],
    "material": ["material", "fabric", "composition"],
    "size": ["size", "dimensions", "dimension"],
    "color": ["color", "colour", "shade"],
    "price": ["price", "unit_price", "retail_price", "msrp"],
    "image_url": ["image_url", "image", "images", "photo_url", "image_src"],
}


class RowError(BaseModel):
    row_index: int
    raw_row: Dict[str, Any]
    error_code: str
    error_message: str


class ParsedRow(BaseModel):
    row_index: int
    sku: str
    title: str
    description: str
    category: str
    brand: Optional[str] = None
    model: Optional[str] = None
    material: Optional[str] = None
    size: Optional[str] = None
    image_url: Optional[str] = None
    attributes: Dict[str, Any]
    raw_snapshot: Dict[str, Any]


def detect_column_mappings(header_columns: List[str], user_mapping: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """
    Constructs canonical column mapping. Applies user overrides first,
    then fills unmapped canonical fields using heuristic alias matching.
    """
    mapping = dict(user_mapping or {})
    lower_headers = {col.lower().strip().replace(" ", "_"): col for col in header_columns}

    for canonical_field, aliases in STANDARD_COLUMN_ALIASES.items():
        if canonical_field in mapping and mapping[canonical_field] in header_columns:
            continue

        for alias in aliases:
            if alias in lower_headers:
                mapping[canonical_field] = lower_headers[alias]
                break

    return mapping


def stream_csv_rows(
    file_stream: BinaryIO,
    field_mapping: Optional[Dict[str, str]] = None,
    default_category: str = "General",
) -> Generator[Tuple[Optional[ParsedRow], Optional[RowError]], None, None]:
    """
    Memory-bounded streaming CSV parser.
    Reads chunk-by-chunk using TextIOWrapper and csv.DictReader.
    Emits (ParsedRow, None) for valid rows, or (None, RowError) for malformed rows.
    """
    text_stream = io.TextIOWrapper(file_stream, encoding="utf-8-sig", errors="replace")

    # Sample beginning of stream to sniff delimiter
    sample = text_stream.read(4096)
    text_stream.seek(0)

    try:
        sniffer = csv.Sniffer()
        dialect = sniffer.sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel

    reader = csv.DictReader(text_stream, dialect=dialect)
    if not reader.fieldnames:
        yield None, RowError(
            row_index=0,
            raw_row={},
            error_code="EMPTY_FILE",
            error_message="CSV file does not contain header columns.",
        )
        return

    active_mapping = detect_column_mappings(reader.fieldnames, field_mapping)
    sku_col = active_mapping.get("sku")
    title_col = active_mapping.get("title")

    for idx, raw_row in enumerate(reader, start=1):
        # 1. Validate mandatory fields
        raw_sku = str(raw_row.get(sku_col, "") if sku_col else "").strip()
        raw_title = str(raw_row.get(title_col, "") if title_col else "").strip()

        if not raw_sku:
            yield None, RowError(
                row_index=idx,
                raw_row=raw_row,
                error_code="MISSING_SKU",
                error_message=f"Row {idx} is missing mandatory SKU / identifier.",
            )
            continue

        if not raw_title:
            yield None, RowError(
                row_index=idx,
                raw_row=raw_row,
                error_code="MISSING_TITLE",
                error_message=f"Row {idx} (SKU: '{raw_sku}') is missing mandatory product title.",
            )
            continue

        # 2. Extract standard fields
        desc_col = active_mapping.get("description")
        cat_col = active_mapping.get("category")
        brand_col = active_mapping.get("brand")
        model_col = active_mapping.get("model")
        mat_col = active_mapping.get("material")
        size_col = active_mapping.get("size")
        img_col = active_mapping.get("image_url")

        description = str(raw_row.get(desc_col, "") if desc_col else "").strip()
        category = str(raw_row.get(cat_col, "") if cat_col else "").strip() or default_category
        brand = str(raw_row.get(brand_col, "") if brand_col else "").strip() or None
        model = str(raw_row.get(model_col, "") if model_col else "").strip() or None
        material = str(raw_row.get(mat_col, "") if mat_col else "").strip() or None
        size = str(raw_row.get(size_col, "") if size_col else "").strip() or None
        image_url = str(raw_row.get(img_col, "") if img_col else "").strip() or None

        # 3. Gather extra attributes
        standard_cols = set(active_mapping.values())
        attributes = {}
        for col_name, val in raw_row.items():
            if col_name not in standard_cols and val:
                attributes[col_name.strip()] = str(val).strip()

        if material:
            attributes["material"] = material
        if size:
            attributes["size"] = size
        if model:
            attributes["model"] = model

        # Canonical raw snapshot for immutable storage
        raw_snapshot = {
            "sku": raw_sku,
            "title": raw_title,
            "description": description,
            "category": category,
            "brand": brand,
            "model": model,
            "material": material,
            "size": size,
            "image_url": image_url,
            "attributes": attributes,
        }

        yield ParsedRow(
            row_index=idx,
            sku=raw_sku,
            title=raw_title,
            description=description,
            category=category,
            brand=brand,
            model=model,
            material=material,
            size=size,
            image_url=image_url,
            attributes=attributes,
            raw_snapshot=raw_snapshot,
        ), None
