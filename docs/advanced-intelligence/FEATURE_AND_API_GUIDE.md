# Phase 3 Feature & API Guide

Base prefix: `/v1`

## Competitors

- `POST/GET/PATCH /competitors/sources`
- `POST /competitors/sources/{id}/ingest-csv|ingest-rows|sync|scan-changes`
- `GET /competitors/products`, `GET /competitors/products/{id}/observations`
- `POST /competitors/matches/run`, `GET /competitors/matches`, `POST /competitors/matches/{id}/decision`
- `GET /competitors/matches/{id}/benchmark`, `GET /competitors/matches/{id}/price-compare`
- `GET /competitors/assortment-gaps`
- `GET /competitors/products/merchant/{id}/benchmarks`

## Visual

- `POST /visual/assets/upload`, `POST /visual/assets/from-url`, `GET /visual/assets`
- `POST /visual/assets/{id}/analyze`, `GET /visual/analyses`
- `POST /visual/duplicates/scan`, `GET /visual/duplicates`

OCR candidates use `source_type=ocr` in ProductEvidence conflict workflow. No image generation; no Shopify image writeback.

## Commercial

- `GET /commercial/connectors/capabilities`
- `POST/GET /commercial/sources`
- `POST /commercial/sources/{id}/ingest-csv|ingest-rows|sync`
- `GET /commercial/revenue/overview`, `GET /commercial/revenue/products/{id}`
- `GET /commercial/impact-windows`, `GET /commercial/diagnostics`

Null ≠ zero. Totals are per-source to avoid double-counting. Live connectors are contract-mocked / NOT VALIDATED without credentials.

## Opportunities

- `GET /opportunities/config`
- `POST /opportunities/recompute`
- `GET /opportunities`
- `GET /opportunities/products/{id}/intelligence`
