import csv
import io
import logging
from typing import Any, BinaryIO, Dict, Generator, Iterable, List, Optional, Tuple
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


def _cell_to_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _parse_mapped_row(
    idx: int,
    raw_row: Dict[str, Any],
    active_mapping: Dict[str, str],
    default_category: str = "General",
) -> Tuple[Optional[ParsedRow], Optional[RowError]]:
    """Shared row validation + normalization for CSV and XLSX."""
    sku_col = active_mapping.get("sku")
    title_col = active_mapping.get("title")

    raw_sku = _cell_to_str(raw_row.get(sku_col, "") if sku_col else "")
    raw_title = _cell_to_str(raw_row.get(title_col, "") if title_col else "")

    if not raw_sku:
        return None, RowError(
            row_index=idx,
            raw_row=raw_row,
            error_code="MISSING_SKU",
            error_message=f"Row {idx} is missing mandatory SKU / identifier.",
        )

    if not raw_title:
        return None, RowError(
            row_index=idx,
            raw_row=raw_row,
            error_code="MISSING_TITLE",
            error_message=f"Row {idx} (SKU: '{raw_sku}') is missing mandatory product title.",
        )

    desc_col = active_mapping.get("description")
    cat_col = active_mapping.get("category")
    brand_col = active_mapping.get("brand")
    model_col = active_mapping.get("model")
    mat_col = active_mapping.get("material")
    size_col = active_mapping.get("size")
    img_col = active_mapping.get("image_url")

    description = _cell_to_str(raw_row.get(desc_col, "") if desc_col else "")
    category = _cell_to_str(raw_row.get(cat_col, "") if cat_col else "") or default_category
    brand = _cell_to_str(raw_row.get(brand_col, "") if brand_col else "") or None
    model = _cell_to_str(raw_row.get(model_col, "") if model_col else "") or None
    material = _cell_to_str(raw_row.get(mat_col, "") if mat_col else "") or None
    size = _cell_to_str(raw_row.get(size_col, "") if size_col else "") or None
    image_url = _cell_to_str(raw_row.get(img_col, "") if img_col else "") or None

    standard_cols = set(active_mapping.values())
    attributes: Dict[str, Any] = {}
    for col_name, val in raw_row.items():
        if col_name not in standard_cols and val not in (None, ""):
            attributes[str(col_name).strip()] = _cell_to_str(val)

    if material:
        attributes["material"] = material
    if size:
        attributes["size"] = size
    if model:
        attributes["model"] = model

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

    return ParsedRow(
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

    active_mapping = detect_column_mappings(list(reader.fieldnames), field_mapping)

    for idx, raw_row in enumerate(reader, start=1):
        yield _parse_mapped_row(idx, raw_row, active_mapping, default_category)


def stream_xlsx_rows(
    file_stream: BinaryIO,
    field_mapping: Optional[Dict[str, str]] = None,
    default_category: str = "General",
) -> Generator[Tuple[Optional[ParsedRow], Optional[RowError]], None, None]:
    """
    Streaming-ish XLSX parser using openpyxl read-only mode.
    Uses the first worksheet; first non-empty row is treated as the header.
    """
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        yield None, RowError(
            row_index=0,
            raw_row={},
            error_code="XLSX_DEPENDENCY_MISSING",
            error_message="openpyxl is required to parse .xlsx files. Install with: pip install openpyxl",
        )
        raise RuntimeError(
            "openpyxl is required to parse .xlsx files. Install with: pip install openpyxl"
        ) from exc

    try:
        workbook = load_workbook(filename=file_stream, read_only=True, data_only=True)
    except Exception as exc:
        yield None, RowError(
            row_index=0,
            raw_row={},
            error_code="XLSX_PARSE_ERROR",
            error_message=f"Unable to open Excel workbook: {exc}",
        )
        return

    try:
        sheet = workbook.active
        rows_iter: Iterable[Tuple[Any, ...]] = sheet.iter_rows(values_only=True)

        header_row = None
        for candidate in rows_iter:
            if candidate is None:
                continue
            if any(cell is not None and str(cell).strip() != "" for cell in candidate):
                header_row = candidate
                break

        if not header_row:
            yield None, RowError(
                row_index=0,
                raw_row={},
                error_code="EMPTY_FILE",
                error_message="Excel file does not contain header columns.",
            )
            return

        fieldnames: List[str] = []
        for i, cell in enumerate(header_row):
            name = _cell_to_str(cell) or f"column_{i + 1}"
            fieldnames.append(name)

        active_mapping = detect_column_mappings(fieldnames, field_mapping)

        for idx, values in enumerate(rows_iter, start=1):
            if values is None:
                continue
            # Skip fully blank rows
            if all(cell is None or str(cell).strip() == "" for cell in values):
                continue

            raw_row: Dict[str, Any] = {}
            for col_idx, col_name in enumerate(fieldnames):
                raw_row[col_name] = values[col_idx] if col_idx < len(values) else None

            yield _parse_mapped_row(idx, raw_row, active_mapping, default_category)
    finally:
        workbook.close()


def stream_catalog_rows(
    file_stream: BinaryIO,
    filename_or_ext: str,
    field_mapping: Optional[Dict[str, str]] = None,
    default_category: str = "General",
) -> Generator[Tuple[Optional[ParsedRow], Optional[RowError]], None, None]:
    """
    Dispatches to CSV or XLSX parser based on filename / extension.
    """
    name = (filename_or_ext or "").lower().strip()
    ext = name.rsplit(".", 1)[-1] if "." in name else name

    if ext == "xlsx":
        yield from stream_xlsx_rows(
            file_stream=file_stream,
            field_mapping=field_mapping,
            default_category=default_category,
        )
    elif ext in {"csv", "txt"} or not ext:
        yield from stream_csv_rows(
            file_stream=file_stream,
            field_mapping=field_mapping,
            default_category=default_category,
        )
    else:
        yield None, RowError(
            row_index=0,
            raw_row={},
            error_code="UNSUPPORTED_FORMAT",
            error_message=f"Unsupported file format '.{ext}'. Supported formats: .csv, .xlsx",
        )
