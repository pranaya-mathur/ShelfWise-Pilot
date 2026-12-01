"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  api,
  type EvidenceConflictGroup,
  type EvidenceOut,
  type ProductWorkspaceItem,
} from "@/lib/api";

const STATUS_STYLE: Record<string, string> = {
  ACTIVE: "bg-emerald-50 text-emerald-700 border-emerald-200",
  CONFLICTED: "bg-rose-50 text-rose-700 border-rose-200",
  SUPERSEDED: "bg-slate-100 text-slate-600 border-slate-200",
  REJECTED: "bg-slate-100 text-slate-500 border-slate-200",
};

export default function ProductKnowledge() {
  const [products, setProducts] = useState<ProductWorkspaceItem[]>([]);
  const [productId, setProductId] = useState<string>("");
  const [evidence, setEvidence] = useState<EvidenceOut[]>([]);
  const [conflicts, setConflicts] = useState<EvidenceConflictGroup[]>([]);
  const [attribute, setAttribute] = useState("");
  const [value, setValue] = useState("");
  const [sourceRef, setSourceRef] = useState("");
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const fail = (e: unknown, fallback: string) => setError(e instanceof Error ? e.message : fallback);

  const loadConflicts = useCallback(async () => {
    try {
      setConflicts(await api.listEvidenceConflicts());
    } catch (e) {
      fail(e, "Failed to load conflicts");
    }
  }, []);

  const loadEvidence = useCallback(async (id: string) => {
    if (!id) {
      setEvidence([]);
      return;
    }
    try {
      setEvidence(await api.listProductEvidence(id));
    } catch (e) {
      fail(e, "Failed to load evidence");
    }
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const res = await api.getProductsWorkspace({ limit: 100 });
        setProducts(res.items);
        if (res.items.length) setProductId(res.items[0].id);
      } catch (e) {
        fail(e, "Failed to load products");
      }
    })();
    void loadConflicts();
  }, [loadConflicts]);

  useEffect(() => {
    void loadEvidence(productId);
  }, [productId, loadEvidence]);

  const refresh = async () => {
    await Promise.all([loadEvidence(productId), loadConflicts()]);
  };

  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!productId) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const ev = await api.addProductEvidence(productId, {
        attribute,
        value,
        source_type: "manual",
        source_ref: sourceRef,
      });
      setMessage(
        ev.deduplicated
          ? "Already recorded (deduplicated)."
          : ev.status === "CONFLICTED"
            ? "Saved, but it conflicts with existing data. Resolve the conflict before AI may use this fact."
            : "Evidence saved and available to ground AI proposals."
      );
      setAttribute("");
      setValue("");
      await refresh();
    } catch (err) {
      fail(err, "Failed to add evidence");
    } finally {
      setBusy(false);
    }
  };

  const onPdf = async (file: File | undefined) => {
    if (!file || !productId) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const res = await api.uploadEvidencePdf(productId, file);
      setMessage(`${res.extraction.message} (OCR is not supported; text-layer PDFs only.)`);
      await refresh();
    } catch (err) {
      fail(err, "PDF upload failed");
    } finally {
      setBusy(false);
    }
  };

  const resolve = async (id: string, decision: "accept" | "reject") => {
    const note = (notes[id] || "").trim();
    if (note.length < 3) {
      setError("A resolution note (at least 3 characters) is required.");
      return;
    }
    setError(null);
    try {
      await api.resolveEvidenceConflict(id, decision, note);
      setNotes((n) => ({ ...n, [id]: "" }));
      await refresh();
    } catch (err) {
      fail(err, "Failed to resolve");
    }
  };

  return (
    <div className="space-y-5" data-testid="product-knowledge">
      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}
      {message && <div className="p-3 text-xs rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200">{message}</div>}

      <section className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 space-y-2">
        <h3 className="text-sm font-semibold">Open evidence conflicts ({conflicts.length})</h3>
        <p className="text-xs text-slate-500">
          Conflicting facts are excluded from AI grounding until a person resolves them.
        </p>
        {conflicts.length === 0 && <p className="text-xs text-slate-500">No unresolved conflicts.</p>}
        {conflicts.map((g) => (
          <div key={g.conflict_group} className="p-3 rounded-lg border border-rose-200 bg-rose-50/40 space-y-2">
            <div className="text-xs font-semibold">
              {g.attribute}
              {g.conflicts_with_snapshot && <span className="ml-2 font-normal text-rose-700">(contradicts the stored product data)</span>}
            </div>
            {g.evidence.map((ev) => (
              <div key={ev.id} className="flex flex-wrap items-center gap-2 text-xs">
                <span className="font-mono">{ev.value}</span>
                <span className="text-slate-500">
                  {ev.source_type}
                  {ev.source_ref ? ` · ${ev.source_ref}` : ""}
                </span>
                <input
                  aria-label={`Resolution note for ${ev.id}`}
                  placeholder="Resolution note (required)"
                  className="flex-1 min-w-[10rem] px-2 py-1 rounded border border-slate-300 dark:border-slate-700 bg-transparent"
                  value={notes[ev.id] || ""}
                  onChange={(e) => setNotes((n) => ({ ...n, [ev.id]: e.target.value }))}
                />
                <button className="px-2 py-1 rounded bg-emerald-600 text-white" onClick={() => resolve(ev.id, "accept")}>
                  Accept
                </button>
                <button className="px-2 py-1 rounded border border-slate-300" onClick={() => resolve(ev.id, "reject")}>
                  Reject
                </button>
              </div>
            ))}
          </div>
        ))}
      </section>

      <section className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <label className="text-xs font-semibold" htmlFor="pk-product">
            Product
          </label>
          <select
            id="pk-product"
            className="px-2 py-1 text-xs rounded border border-slate-300 dark:border-slate-700 bg-transparent"
            value={productId}
            onChange={(e) => setProductId(e.target.value)}
          >
            {products.length === 0 && <option value="">No products</option>}
            {products.map((p) => (
              <option key={p.id} value={p.id}>
                {p.sku} — {p.title || "Untitled"}
              </option>
            ))}
          </select>
          <label className="text-xs px-2 py-1 rounded border border-slate-300 cursor-pointer">
            Upload text PDF
            <input
              type="file"
              accept="application/pdf"
              className="hidden"
              aria-label="Upload PDF datasheet"
              onChange={(e) => onPdf(e.target.files?.[0])}
            />
          </label>
        </div>

        <form onSubmit={add} className="flex flex-wrap items-end gap-2">
          <input
            aria-label="Attribute"
            required
            placeholder="Attribute (e.g. battery life)"
            className="px-2 py-1 text-xs rounded border border-slate-300 dark:border-slate-700 bg-transparent"
            value={attribute}
            onChange={(e) => setAttribute(e.target.value)}
          />
          <input
            aria-label="Value"
            required
            placeholder="Value (e.g. 30 hours)"
            className="px-2 py-1 text-xs rounded border border-slate-300 dark:border-slate-700 bg-transparent"
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
          <input
            aria-label="Source reference"
            placeholder="Source (URL / document)"
            className="px-2 py-1 text-xs rounded border border-slate-300 dark:border-slate-700 bg-transparent"
            value={sourceRef}
            onChange={(e) => setSourceRef(e.target.value)}
          />
          <button disabled={busy || !productId} className="px-3 py-1 text-xs rounded bg-emerald-600 text-white disabled:opacity-50">
            Add evidence
          </button>
        </form>

        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="py-1">Attribute</th>
              <th>Value</th>
              <th>Source</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {evidence.map((ev) => (
              <tr key={ev.id} className="border-t border-slate-100 dark:border-slate-800">
                <td className="py-1 font-medium">{ev.attribute}</td>
                <td>{ev.value}</td>
                <td className="text-slate-500">
                  {ev.source_type}
                  {ev.source_ref ? ` · ${ev.source_ref}` : ""}
                </td>
                <td>
                  <span className={`px-2 py-0.5 rounded-full border ${STATUS_STYLE[ev.status] || ""}`}>{ev.status}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {evidence.length === 0 && <p className="text-xs text-slate-500">No evidence recorded for this product yet.</p>}
      </section>
    </div>
  );
}
