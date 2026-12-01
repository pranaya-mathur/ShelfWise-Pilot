import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    api: {
      ...actual.api,
      getLatestAuditRun: vi.fn(),
      listAuditRules: vi.fn(),
      getAuditPacks: vi.fn(),
      runAuditWithRuleSet: vi.fn(),
      getSeoOverview: vi.fn(),
      getSeoProduct: vi.fn(),
    },
  };
});

import CatalogAuditWorkspace from "./CatalogAuditWorkspace";
import SeoIntelligence from "./SeoIntelligence";
import { api } from "@/lib/api";

describe("CatalogAuditWorkspace", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows coverage honestly, including not-evaluated counts", async () => {
    vi.mocked(api.getLatestAuditRun).mockResolvedValue({
      id: "r1",
      rule_set_version: "v2.0.0",
      status: "COMPLETED",
      created_at: "",
      summary_scores: {
        items_evaluated: 3,
        overall_score: 72,
        coverage: {
          total_rules: 210, evaluated: 100, not_evaluated: 20, not_applicable: 90, applicable: 120, evaluated_ratio: 0.8333,
          by_area: { seo: { pass: 3, fail: 2, not_applicable: 0, not_evaluated: 5 } },
          missing_inputs: { seo_title: 3 },
        },
        pack_distribution: { electronics: 3 },
      },
    } as never);
    vi.mocked(api.listAuditRules).mockResolvedValue(new Array(73).fill(0).map((_, i) => ({ rule_id: `r${i}` })) as never);
    vi.mocked(api.getAuditPacks).mockResolvedValue({ rule_set_version: "v2.0.0", packs: [{ pack: "electronics", keywords: [], required: [{ rule: "x", label: "Connectivity", aliases: [], severity: "CRITICAL" }] }] });
    render(<CatalogAuditWorkspace />);
    expect(await screen.findByText("83%")).toBeInTheDocument();
    expect(screen.getByText(/20 rule checks could not be evaluated/)).toBeInTheDocument();
    expect(screen.getByText(/seo_title \(3\)/)).toBeInTheDocument();
    expect(screen.getByText("Connectivity")).toBeInTheDocument();
  });

  it("runs the selected rule set and surfaces errors", async () => {
    vi.mocked(api.getLatestAuditRun).mockResolvedValue(null);
    vi.mocked(api.listAuditRules).mockResolvedValue([] as never);
    vi.mocked(api.getAuditPacks).mockResolvedValue({ rule_set_version: "v2.0.0", packs: [] });
    vi.mocked(api.runAuditWithRuleSet).mockRejectedValue(new Error("Unknown rule_set_version"));
    render(<CatalogAuditWorkspace />);
    await screen.findByText(/No audit has been run yet/);
    fireEvent.click(screen.getByRole("button", { name: /run audit/i }));
    await waitFor(() => expect(api.runAuditWithRuleSet).toHaveBeenCalledWith("v2.0.0"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Unknown rule_set_version");
  });
});

describe("SeoIntelligence", () => {
  beforeEach(() => vi.clearAllMocks());

  it("states that search volume is unavailable and renders grounded suggestions", async () => {
    vi.mocked(api.getSeoOverview).mockResolvedValue({
      products_analyzed: 1, average_score: 40, top_issues: [{ rule_id: "v2.seo.brand_in_title", products_affected: 1 }],
      missing_inputs: { seo_title: 1 }, lowest_scoring: [{ product_id: "p1", sku: "A-1", score: 40, issues: 2 }],
      search_volume: null, data_limits: "No keyword search-volume, ranking or traffic data is available",
    });
    vi.mocked(api.getSeoProduct).mockResolvedValue({
      product_id: "p1", sku: "A-1", title: "Headphones", score: 40, checks_evaluated: 5, checks_passed: 2, checks_not_evaluated: 2,
      not_evaluated: [], data_limits: "",
      recommendations: [{ rule_id: "v2.seo.brand_in_title", severity: "WARNING", field: "title", finding: "Brand missing from title.", evidence: "x", action: "Prefix brand", suggested_value: "Acme Headphones" }],
    });
    render(<SeoIntelligence />);
    expect(await screen.findByText(/No keyword search-volume/)).toBeInTheDocument();
    expect(screen.getByText("Not available")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "View" }));
    expect(await screen.findByText(/Suggested: Acme Headphones/)).toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    vi.mocked(api.getSeoOverview).mockResolvedValue({
      products_analyzed: 0, average_score: null, top_issues: [], missing_inputs: {}, lowest_scoring: [], search_volume: null, data_limits: "limits",
    });
    render(<SeoIntelligence />);
    expect(await screen.findByText(/No products yet/)).toBeInTheDocument();
  });
});
