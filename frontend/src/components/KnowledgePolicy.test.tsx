import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    api: {
      ...actual.api,
      getProductsWorkspace: vi.fn(),
      listProductEvidence: vi.fn(),
      listEvidenceConflicts: vi.fn(),
      addProductEvidence: vi.fn(),
      resolveEvidenceConflict: vi.fn(),
      listBrandPolicies: vi.fn(),
      getEffectivePolicy: vi.fn(),
      createBrandPolicy: vi.fn(),
      listAiFields: vi.fn(),
      fetchSuggestions: vi.fn(),
      generateSuggestions: vi.fn(),
    },
  };
});

import ProductKnowledge from "./ProductKnowledge";
import BrandPolicies from "./BrandPolicies";
import AiOptimization from "./AiOptimization";
import { api } from "@/lib/api";

describe("ProductKnowledge", () => {
  beforeEach(() => vi.clearAllMocks());

  it("requires a resolution note before resolving conflicts", async () => {
    vi.mocked(api.getProductsWorkspace).mockResolvedValue({ items: [{ id: "p1", sku: "S1", title: "T" }], total: 1, limit: 100, offset: 0 });
    vi.mocked(api.listProductEvidence).mockResolvedValue([]);
    vi.mocked(api.listEvidenceConflicts).mockResolvedValue([
      {
        conflict_group: "g1",
        product_id: "p1",
        attribute: "battery_life",
        conflicts_with_snapshot: true,
        evidence: [
          { id: "e1", product_id: "p1", attribute: "battery_life", value: "20 hours", source_type: "manual", source_ref: "", status: "CONFLICTED", conflicts_with_snapshot: true, created_at: "" },
        ],
      },
    ]);
    vi.mocked(api.resolveEvidenceConflict).mockResolvedValue({} as never);
    render(<ProductKnowledge />);
    await screen.findByText(/Open evidence conflicts \(1\)/);
    fireEvent.click(screen.getByText("Accept"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/resolution note/i);
    expect(api.resolveEvidenceConflict).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Resolution note for e1"), { target: { value: "verified datasheet" } });
    fireEvent.click(screen.getByText("Accept"));
    await waitFor(() => expect(api.resolveEvidenceConflict).toHaveBeenCalledWith("e1", "accept", "verified datasheet"));
  });
});

describe("BrandPolicies", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows precedence, system bans, and creates a policy", async () => {
    vi.mocked(api.listBrandPolicies).mockResolvedValue([]);
    vi.mocked(api.getEffectivePolicy).mockResolvedValue({ effective: null, system_banned_terms: ["replica"], precedence: ["system", "store", "org"] });
    vi.mocked(api.createBrandPolicy).mockResolvedValue({} as never);
    render(<BrandPolicies />);
    await screen.findByText(/System-banned: replica/);
    fireEvent.change(screen.getByLabelText("Banned terms"), { target: { value: "cheap, knockoff" } });
    fireEvent.click(screen.getByText("Create policy"));
    await waitFor(() =>
      expect(api.createBrandPolicy).toHaveBeenCalledWith(
        expect.objectContaining({ rules: expect.objectContaining({ banned_terms: ["cheap", "knockoff"] }) })
      )
    );
  });
});

describe("AiOptimization", () => {
  beforeEach(() => vi.clearAllMocks());

  it("flags non-Shopify fields and sends selected fields", async () => {
    vi.mocked(api.listAiFields).mockResolvedValue({
      writeback_note: "Only mapped fields publish.",
      fields: [
        { name: "title", label: "Product title", kind: "text", shopify_writable: true, format: "text" },
        { name: "tags", label: "Tags", kind: "list", shopify_writable: false, format: "comma" },
      ],
    });
    vi.mocked(api.fetchSuggestions).mockResolvedValue([]);
    vi.mocked(api.generateSuggestions).mockResolvedValue({ generated_suggestions_count: 2, proposals_summary: {} });
    render(<AiOptimization />);
    await screen.findByText("Review / export only");
    fireEvent.click(screen.getByLabelText("Tags"));
    fireEvent.click(screen.getByText("Generate grounded suggestions"));
    await waitFor(() => expect(api.generateSuggestions).toHaveBeenCalled());
    const args = vi.mocked(api.generateSuggestions).mock.calls[0];
    expect(args[2]).toEqual(expect.arrayContaining(["title", "description", "tags"]));
  });
});
