import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    api: {
      ...actual.api,
      listMonitoringEvents: vi.fn(),
      getMonitoringSummary: vi.fn(),
      scanMonitoring: vi.fn(),
      resolveMonitoringEvent: vi.fn(),
      acknowledgeMonitoringEvent: vi.fn(),
      fetchPublishJobs: vi.fn(),
      listPostPublishChecks: vi.fn(),
      rollbackPublish: vi.fn(),
      getImpactAnalytics: vi.fn(),
      getOverviewMetrics: vi.fn(),
    },
  };
});

import MonitoringCenter from "./MonitoringCenter";
import PublishingCenter from "./PublishingCenter";
import ImpactAnalytics from "./ImpactAnalytics";
import OverviewMetrics from "./OverviewMetrics";
import { api } from "@/lib/api";

const event = {
  id: "ev1", event_type: "PUBLISH_FAILED", severity: "WARNING" as const, status: "OPEN" as const, title: "Publish failed",
  occurrence_count: 3, payload: {}, first_seen_at: "", last_seen_at: "",
};

describe("MonitoringCenter", () => {
  beforeEach(() => vi.clearAllMocks());

  it("groups repeats and requires a note to resolve", async () => {
    vi.mocked(api.listMonitoringEvents).mockResolvedValue({ items: [event], total: 1 });
    vi.mocked(api.getMonitoringSummary).mockResolvedValue({ by_status: { OPEN: 1 }, unresolved_by_severity: { WARNING: 1 }, unread_notifications: 1 });
    vi.mocked(api.resolveMonitoringEvent).mockResolvedValue({ ...event, status: "RESOLVED" });
    render(<MonitoringCenter />);
    await screen.findByText("Publish failed");
    expect(screen.getByText("×3")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Resolve"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/resolution note/i);
    expect(api.resolveMonitoringEvent).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Resolution note for ev1"), { target: { value: "credentials rotated" } });
    fireEvent.click(screen.getByText("Resolve"));
    await waitFor(() => expect(api.resolveMonitoringEvent).toHaveBeenCalledWith("ev1", "credentials rotated"));
  });
});

describe("PublishingCenter", () => {
  beforeEach(() => vi.clearAllMocks());

  it("offers rollback only for verified publishes and demands a reason", async () => {
    vi.mocked(api.fetchPublishJobs).mockResolvedValue([
      { id: "j1", org_id: "o", store_id: "s", approved_changeset_id: "c", status: "SUCCEEDED", preflight_passed: true, published_fields: ["title"], verified_live: true, created_at: "2026-01-01T00:00:00Z" },
      { id: "j2", org_id: "o", store_id: "s", approved_changeset_id: "c2", status: "FAILED", preflight_passed: true, published_fields: ["title"], verified_live: false, error_message: "rejected", created_at: "2026-01-01T00:00:00Z" },
    ]);
    vi.mocked(api.listPostPublishChecks).mockResolvedValue([
      { id: "k1", publish_job_id: "j1", changeset_id: "c", product_id: "p", status: "VERIFIED", kind: "PUBLISH", fields: ["title"], score_before: 50, score_after: 62, score_delta: 12, issues_before: 5, issues_after: 3, rule_set_version: "v1.0.0", created_at: "" },
    ]);
    vi.mocked(api.rollbackPublish).mockResolvedValue({ rollback_changeset_id: "r", source_job_id: "j1", fields: ["title"], status: "PENDING_EXPORT", executed: false });
    render(<PublishingCenter />);
    await screen.findByText(/score 50 → 62 \(\+12\)/);
    expect(screen.getAllByText("Prepare rollback")).toHaveLength(1);
    fireEvent.click(screen.getByText("Prepare rollback"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/rollback reason/i);
    fireEvent.change(screen.getByLabelText("Rollback reason for j1"), { target: { value: "wrong tone" } });
    fireEvent.click(screen.getByText("Prepare rollback"));
    await waitFor(() => expect(api.rollbackPublish).toHaveBeenCalledWith("j1", "wrong tone", false));
    expect(await screen.findByText(/NOT sent to Shopify yet/)).toBeInTheDocument();
  });
});

describe("ImpactAnalytics / OverviewMetrics", () => {
  beforeEach(() => vi.clearAllMocks());

  const empty = {
    window_days: 30,
    totals: { publishes_verified: 0, rollbacks: 0, publishes_rolled_back: 0, products_changed: 0, fields_published: {}, changesets_by_status: {} },
    review: { suggestions_total: 0, by_status: {} },
    quality: { checks_with_scores: 0, avg_score_before: null, avg_score_after: null, avg_score_delta: null, improved: 0, regressed: 0, unchanged: 0, net_issues_resolved: 0 },
    timeline: [], products: [], revenue: null, traffic: null, conversion: null, data_limits: "No revenue, traffic or conversion data is collected.",
  };

  it("never shows measured impact when there is no data and states the data limits", async () => {
    vi.mocked(api.getImpactAnalytics).mockResolvedValue(empty);
    render(<ImpactAnalytics />);
    await screen.findByText(/No verified publishes in this window/);
    expect(screen.getByText(/No revenue, traffic or conversion/)).toBeInTheDocument();
    expect(screen.getByText("Not measured")).toBeInTheDocument();
  });

  it("renders real overview numbers", async () => {
    vi.mocked(api.getOverviewMetrics).mockResolvedValue({
      catalog: { products: 120, audited_products: 100, avg_quality_score: 71.5 },
      last_audit: { id: "a", rule_set_version: "v2.0.0", created_at: "" },
      ai_review: { suggestions_by_status: {}, pending_review: 7, blocked: 2 },
      publishing: { changesets_by_status: {}, pending_publish: 3, published: 9, needs_attention: 1 },
      monitoring: { unresolved_by_severity: {}, unresolved_total: 4 },
      knowledge: { open_evidence_conflicts: 2 },
      sync: null,
    });
    render(<OverviewMetrics />);
    await screen.findByText("120");
    expect(screen.getByText("71.5")).toBeInTheDocument();
    expect(screen.getByText("No sync yet")).toBeInTheDocument();
  });
});
