import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    submitReviewDecision: vi.fn(),
    submitBulkDecision: vi.fn(),
  };
});

import SuggestionQueue from "./SuggestionQueue";
import { submitReviewDecision, submitBulkDecision, type SuggestionItem } from "@/lib/api";

const decisionMock = vi.mocked(submitReviewDecision);
const bulkMock = vi.mocked(submitBulkDecision);

const suggestion: SuggestionItem = {
  id: "s1",
  product_version_id: "pv1",
  product_id: "p1",
  sku: "SKU-1",
  product_title: "Old title",
  status: "PENDING_REVIEW",
  created_at: "2026-01-01T00:00:00Z",
  proposed_patch: {
    proposals: [
      { field: "title", proposed_text: "New better title", supported_by: ["brand"] },
    ],
  },
  validation_result: {},
};

function renderQueue(onRefreshData = vi.fn()) {
  render(
    <SuggestionQueue
      suggestions={[suggestion]}
      usageSummary={null}
      reviewSummary={{
        total_suggestions: 1,
        pending_review: 1,
        approved: 0,
        partially_approved: 0,
        rejected: 0,
        blocked: 0,
        changesets_pending_export: 0,
      }}
      loading={false}
      onGenerateSuggestions={() => {}}
      onRefreshData={onRefreshData}
    />
  );
  return onRefreshData;
}

describe("SuggestionQueue approval flows", () => {
  let alertMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    decisionMock.mockReset();
    bulkMock.mockReset();
    alertMock = vi.fn();
    vi.stubGlobal("alert", alertMock);
    vi.stubGlobal("confirm", vi.fn(() => true));
    vi.stubGlobal("prompt", vi.fn(() => "off brand"));
  });

  it("approves and refreshes data on success", async () => {
    decisionMock.mockResolvedValue({});
    const refresh = renderQueue();
    fireEvent.click(screen.getByRole("button", { name: /approve changes/i }));
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
    expect(decisionMock).toHaveBeenCalledWith(
      "s1",
      expect.objectContaining({ decision: "APPROVE", approved_fields: ["title"] })
    );
    expect(alertMock).not.toHaveBeenCalled();
  });

  it("shows the failure and does NOT refresh (no false success) when approval fails", async () => {
    decisionMock.mockRejectedValue(new Error("Suggestion is stale"));
    const refresh = renderQueue();
    fireEvent.click(screen.getByRole("button", { name: /approve changes/i }));
    await waitFor(() =>
      expect(alertMock).toHaveBeenCalledWith("Approval failed: Suggestion is stale")
    );
    expect(refresh).not.toHaveBeenCalled();
    // button re-enabled so the reviewer can retry
    expect(screen.getByRole("button", { name: /approve changes/i })).not.toBeDisabled();
  });

  it("shows the failure when decline fails", async () => {
    decisionMock.mockRejectedValue(new Error("forbidden"));
    const refresh = renderQueue();
    fireEvent.click(screen.getByRole("button", { name: /^decline$/i }));
    await waitFor(() => expect(alertMock).toHaveBeenCalledWith("Decline failed: forbidden"));
    expect(refresh).not.toHaveBeenCalled();
  });

  it("shows the failure when bulk approval fails", async () => {
    bulkMock.mockRejectedValue(new Error("Session expired"));
    const refresh = renderQueue();
    fireEvent.click(screen.getByRole("button", { name: /approve all \(1\)/i }));
    await waitFor(() =>
      expect(alertMock).toHaveBeenCalledWith("Batch approval failed: Session expired")
    );
    expect(bulkMock).toHaveBeenCalledWith(["s1"], "APPROVE");
    expect(refresh).not.toHaveBeenCalled();
  });

  it("does not bulk-approve when the reviewer cancels the confirmation", async () => {
    vi.stubGlobal("confirm", vi.fn(() => false));
    renderQueue();
    fireEvent.click(screen.getByRole("button", { name: /approve all \(1\)/i }));
    expect(bulkMock).not.toHaveBeenCalled();
  });
});
