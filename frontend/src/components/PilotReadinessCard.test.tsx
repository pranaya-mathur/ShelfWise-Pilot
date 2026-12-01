import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, fetchSystemReadiness: vi.fn(), fetchObservabilityStats: vi.fn() };
});

import PilotReadinessCard from "./PilotReadinessCard";
import { fetchSystemReadiness, fetchObservabilityStats } from "@/lib/api";

describe("PilotReadinessCard", () => {
  beforeEach(() => {
    vi.mocked(fetchSystemReadiness).mockReset();
    vi.mocked(fetchObservabilityStats).mockReset();
  });

  it("shows an error instead of silently claiming 100% operational when status fails", async () => {
    vi.mocked(fetchSystemReadiness).mockRejectedValue(new Error("Request failed (503)"));
    vi.mocked(fetchObservabilityStats).mockResolvedValue({});
    render(<PilotReadinessCard />);
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("Request failed (503)")
    );
    expect(screen.queryByText("100% Operational")).not.toBeInTheDocument();
    expect(screen.getByText("Status unavailable")).toBeInTheDocument();
  });

  it("reports degraded state from real readiness data", async () => {
    vi.mocked(fetchSystemReadiness).mockResolvedValue({
      status: "DEGRADED",
      checks: { database: { status: "DOWN" } },
    });
    vi.mocked(fetchObservabilityStats).mockResolvedValue({});
    render(<PilotReadinessCard />);
    await waitFor(() => expect(screen.getByText("Degraded")).toBeInTheDocument());
    expect(screen.queryByText("100% Operational")).not.toBeInTheDocument();
  });
});
