import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("@/components/PilotReadinessCard", () => ({ default: () => <div>pilot-readiness-stub</div> }));
vi.mock("@/components/ShopifyConnectCard", () => ({ default: () => <div>shopify-connect-stub</div> }));
vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    api: {
      ...actual.api,
      fetchWorkspace: vi.fn(),
      fetchUsageSummary: vi.fn(),
      getEffectivePolicy: vi.fn(),
      listAiFields: vi.fn(),
      listDataSources: vi.fn(),
      listSyncRuns: vi.fn(),
    },
  };
});

import SettingsWorkspace from "./SettingsWorkspace";
import IntegrationsWorkspace from "./IntegrationsWorkspace";
import Sidebar from "./Sidebar";
import { api } from "@/lib/api";

describe("SettingsWorkspace", () => {
  beforeEach(() => vi.clearAllMocks());

  it("renders workspace, usage, policy and honest field writeback capabilities from the API", async () => {
    vi.mocked(api.fetchWorkspace).mockResolvedValue({
      org_id: "o1", org_name: "Acme Org", status: "ACTIVE", plan: "pilot", quotas: {}, sku_quota_used: 40, sku_quota_limit: 100,
    });
    vi.mocked(api.fetchUsageSummary).mockResolvedValue({
      current_month_tokens: 1200, monthly_token_quota: 100000, quota_used_percentage: 1.2, approximate_cost_usd: 0.01, total_requests: 3, by_model: {},
    });
    vi.mocked(api.getEffectivePolicy).mockResolvedValue({ effective: null, system_banned_terms: ["cure"], precedence: ["system", "store", "org"] });
    vi.mocked(api.listAiFields).mockResolvedValue({
      writeback_note: "Only title and description are written to Shopify.",
      fields: [
        { name: "title", label: "Title", kind: "text", shopify_writable: true, format: "text" },
        { name: "tags", label: "Tags", kind: "list", shopify_writable: false, format: "list" },
      ],
    });
    render(<SettingsWorkspace />);
    expect(await screen.findByText("Acme Org")).toBeInTheDocument();
    expect(screen.getByText("40 / 100 (40%)")).toBeInTheDocument();
    expect(screen.getByText(/No org\/store brand policy defined/)).toBeInTheDocument();
    expect(screen.getByText("Shopify-writable")).toBeInTheDocument();
    expect(screen.getByText("Review / export only")).toBeInTheDocument();
    expect(screen.getByText("pilot-readiness-stub")).toBeInTheDocument();
  });

  it("surfaces load failures instead of hiding them", async () => {
    vi.mocked(api.fetchWorkspace).mockRejectedValue(new Error("boom"));
    vi.mocked(api.fetchUsageSummary).mockRejectedValue(new Error("boom"));
    vi.mocked(api.getEffectivePolicy).mockRejectedValue(new Error("boom"));
    vi.mocked(api.listAiFields).mockRejectedValue(new Error("boom"));
    render(<SettingsWorkspace />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be loaded/i);
  });
});

describe("IntegrationsWorkspace", () => {
  it("lists shopify sources and recent sync runs", async () => {
    vi.mocked(api.listDataSources).mockResolvedValue([
      { id: "d1", source_type: "shopify", name: "Main store", sync_mode: "manual", enabled: true, config: {}, last_status: "SUCCEEDED" },
      { id: "d2", source_type: "csv", name: "Feed", sync_mode: "manual", enabled: true, config: {} },
    ]);
    vi.mocked(api.listSyncRuns).mockResolvedValue([
      { id: "r1", data_source_id: "d1", mode: "FULL", trigger: "manual", status: "SUCCEEDED", pages_fetched: 1, items_seen: 7, items_created: 5, items_updated: 2, items_unchanged: 0, items_failed: 0, items_skipped_fingerprint: 0, missing_flagged: 0, deletions_applied: 0 } as never,
    ]);
    render(<IntegrationsWorkspace />);
    expect(await screen.findByText("Main store")).toBeInTheDocument();
    expect(screen.queryByText("Feed")).not.toBeInTheDocument();
    expect(screen.getByText("shopify-connect-stub")).toBeInTheDocument();
    expect(await screen.findByText("FULL")).toBeInTheDocument();
  });
});

describe("Sidebar navigation", () => {
  it("exposes all 14 required modules", () => {
    render(<Sidebar currentTab="dashboard" onTabChange={() => {}} />);
    for (const label of [
      "Overview", "Data Sources", "Product Catalog", "Catalog Audit", "SEO Intelligence", "AI Optimization", "Review",
      "Publishing", "Product Knowledge", "Brand Policies", "Monitoring", "Impact Analytics", "Integrations", "Settings",
    ]) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
  });
});
