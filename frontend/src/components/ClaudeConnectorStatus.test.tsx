import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import ClaudeConnectorStatus from "./ClaudeConnectorStatus";

vi.mock("@/lib/api", () => ({
  api: {
    getIntegrationInventory: vi.fn(async () => ({
      items: [
        {
          name: "shopify_orders",
          configuration_status: "NOT_CONFIGURED",
          blocker: "read_orders",
        },
      ],
      note: "Sanitized inventory",
    })),
  },
}));

describe("ClaudeConnectorStatus", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders inventory rows and MCP deep links", async () => {
    render(<ClaudeConnectorStatus />);
    expect(screen.getByTestId("claude-connector-status")).toBeInTheDocument();
    expect(screen.getByText(/MCP endpoint/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("shopify_orders")).toBeInTheDocument();
    });
    expect(screen.getByText("NOT_CONFIGURED")).toBeInTheDocument();
  });
});
