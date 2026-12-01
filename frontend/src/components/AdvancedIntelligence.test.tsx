import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import CompetitorIntelligence from "./CompetitorIntelligence";
import VisualIntelligence from "./VisualIntelligence";
import RevenueIntelligence from "./RevenueIntelligence";
import OpportunityIntelligence from "./OpportunityIntelligence";

vi.mock("@/lib/api", () => ({
  api: {
    listCompetitorSources: vi.fn(async () => []),
    listCompetitorMatches: vi.fn(async () => []),
    getAssortmentGaps: vi.fn(async () => ({ competitor_only_count: 0, merchant_uncovered_count: 0 })),
    listVisualAssets: vi.fn(async () => []),
    listVisualAnalyses: vi.fn(async () => []),
    listDuplicateImageGroups: vi.fn(async () => []),
    getRevenueOverview: vi.fn(async () => ({ empty: true, sources: [], note: "Null ≠ zero." })),
    getConnectorCapabilities: vi.fn(async () => ({
      csv: { available: true, live_validated: true },
      ga4: { available: false, live_validated: false },
    })),
    getCommercialImpactWindows: vi.fn(async () => ({
      empty: true,
      count: 0,
      disclaimer: "observed correlations only, not causal",
    })),
    listOpportunities: vi.fn(async () => []),
    getOpportunityConfig: vi.fn(async () => ({
      weights: {
        catalog_quality: 30,
        commercial_impact: 25,
        competitor_gap: 15,
        visual_issues: 10,
        evidence_conflicts: 10,
        monitoring_alerts: 10,
      },
    })),
    recomputeOpportunities: vi.fn(async () => ({ opportunities_written: 0 })),
  },
}));

describe("Advanced intelligence panels", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders competitor empty state honestly", async () => {
    render(<CompetitorIntelligence />);
    await waitFor(() => expect(screen.getByTestId("competitor-empty")).toBeInTheDocument());
  });

  it("renders visual empty state honestly", async () => {
    render(<VisualIntelligence />);
    await waitFor(() => expect(screen.getByTestId("visual-empty")).toBeInTheDocument());
  });

  it("renders revenue empty state and connector note", async () => {
    render(<RevenueIntelligence />);
    await waitFor(() => expect(screen.getByTestId("revenue-empty")).toBeInTheDocument());
    expect(screen.getAllByText(/NOT VALIDATED/i).length).toBeGreaterThan(0);
  });

  it("renders opportunity empty state and weights", async () => {
    render(<OpportunityIntelligence />);
    await waitFor(() => expect(screen.getByTestId("opportunity-empty")).toBeInTheDocument());
    expect(screen.getByText(/catalog 30/i)).toBeInTheDocument();
  });
});
