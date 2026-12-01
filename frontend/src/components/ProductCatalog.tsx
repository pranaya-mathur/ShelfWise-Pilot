"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

type ProductItem = {
  id: string;
  sku: string;
  title?: string;
  brand?: string;
  category?: string;
  quality_score?: number | null;
  issue_count?: number;
  variant_count?: number;
  optimization_status?: string;
  data_source?: string;
};

export default function ProductCatalog() {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<ProductItem[]>([]);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getProductsWorkspace({ q: q || undefined, limit: 50 });
      setItems(data.items || []);
      setTotal(data.total || 0);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load products");
    } finally {
      setLoading(false);
    }
  }, [q]);

  useEffect(() => {
    void load();
  }, [load]);

  const openDetail = async (id: string) => {
    setSelected(id);
    setError(null);
    try {
      const d = await api.getProductDetail(id);
      setDetail(d);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load product detail");
    }
  };

  const bulkAudit = async () => {
    const ids = items.slice(0, 25).map((i) => i.id);
    if (!ids.length) return;
    try {
      await api.bulkAuditProducts(ids);
      setError(null);
      alert("Audit job queued");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Bulk audit failed");
    }
  };

  return (
    <div className="space-y-4 p-4">
      <div className="flex flex-wrap items-center gap-2 justify-between">
        <h2 className="text-xl font-semibold text-slate-900">Product Catalog</h2>
        <button
          type="button"
          onClick={() => void bulkAudit()}
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white"
        >
          Bulk audit (page)
        </button>
      </div>
      <div className="flex gap-2">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search SKU, brand, title…"
          className="flex-1 rounded border border-slate-300 px-3 py-2 text-sm"
        />
        <button type="button" onClick={() => void load()} className="rounded border px-3 py-2 text-sm">
          Search
        </button>
      </div>
      {error && (
        <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">
          {error}
        </div>
      )}
      <p className="text-sm text-slate-600">{loading ? "Loading…" : `${total} products`}</p>
      <div className="overflow-x-auto rounded border border-slate-200 bg-white">
        <table className="min-w-full text-left text-sm">
          <thead className="bg-slate-50 text-slate-600">
            <tr>
              <th className="px-3 py-2">Title</th>
              <th className="px-3 py-2">SKU</th>
              <th className="px-3 py-2">Brand</th>
              <th className="px-3 py-2">Variants</th>
              <th className="px-3 py-2">Score</th>
              <th className="px-3 py-2">Issues</th>
            </tr>
          </thead>
          <tbody>
            {items.map((p) => (
              <tr
                key={p.id}
                className={`cursor-pointer border-t hover:bg-slate-50 ${selected === p.id ? "bg-slate-100" : ""}`}
                onClick={() => void openDetail(p.id)}
              >
                <td className="px-3 py-2">{p.title || "—"}</td>
                <td className="px-3 py-2 font-mono text-xs">{p.sku}</td>
                <td className="px-3 py-2">{p.brand || "—"}</td>
                <td className="px-3 py-2">{p.variant_count ?? 0}</td>
                <td className="px-3 py-2">{p.quality_score ?? "—"}</td>
                <td className="px-3 py-2">{p.issue_count ?? 0}</td>
              </tr>
            ))}
            {!items.length && !loading && (
              <tr>
                <td colSpan={6} className="px-3 py-8 text-center text-slate-500">
                  No products yet. Import a catalog or sync Shopify.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {detail && (
        <div className="rounded border border-slate-200 bg-white p-4 text-sm">
          <h3 className="font-semibold mb-2">Product detail</h3>
          <pre className="max-h-80 overflow-auto text-xs bg-slate-50 p-2 rounded">
            {JSON.stringify(detail, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}
