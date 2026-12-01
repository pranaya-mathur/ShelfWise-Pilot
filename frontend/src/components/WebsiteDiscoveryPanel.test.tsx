import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    api: {
      ...actual.api,
      createDiscovery: vi.fn(),
      getDiscovery: vi.fn(),
      previewDiscoveryUrls: vi.fn(),
      updateDiscoverySelection: vi.fn(),
      confirmDiscovery: vi.fn(),
    },
  };
});

import WebsiteDiscoveryPanel from "./WebsiteDiscoveryPanel";
import { api } from "@/lib/api";

const session = (status: string, extra: Record<string, unknown> = {}) =>
  ({
    id: "d1",
    source_kind: "website",
    seed_url: "https://shop.example/",
    seed_host: "shop.example",
    allowed_hosts: ["shop.example"],
    status,
    stats: { counts: { product: 1, category: 1 } },
    import_ids: [],
    created_at: new Date().toISOString(),
    ...extra,
  }) as never;

describe("WebsiteDiscoveryPanel", () => {
  beforeEach(() => vi.clearAllMocks());

  it("rejects non-http seed URLs client-side", async () => {
    render(<WebsiteDiscoveryPanel />);
    fireEvent.change(screen.getByLabelText(/discovery seed url/i), { target: { value: "ftp://x" } });
    fireEvent.click(screen.getByRole("button", { name: /discover products/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/http/i);
    expect(api.createDiscovery).not.toHaveBeenCalled();
  });

  it("shows preview, classification counts and confirms selection", async () => {
    vi.mocked(api.createDiscovery).mockResolvedValue(session("QUEUED"));
    vi.mocked(api.getDiscovery).mockResolvedValue(session("PREVIEW_READY"));
    vi.mocked(api.previewDiscoveryUrls).mockResolvedValue({
      items: [
        { id: "u1", url: "https://shop.example/products/a", normalized_url: "x", classification: "product", selected: true },
        { id: "u2", url: "https://shop.example/collections/c", normalized_url: "y", classification: "category", selected: false },
      ],
      total: 2,
      limit: 200,
      offset: 0,
    });
    vi.mocked(api.confirmDiscovery).mockResolvedValue({ queued_urls: 1 });

    render(<WebsiteDiscoveryPanel />);
    fireEvent.change(screen.getByLabelText(/discovery seed url/i), { target: { value: "https://shop.example/" } });
    fireEvent.click(screen.getByRole("button", { name: /discover products/i }));

    expect(await screen.findByText("https://shop.example/products/a")).toBeInTheDocument();
    expect(screen.getByText("product: 1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /confirm & import selected/i }));
    await waitFor(() => expect(api.confirmDiscovery).toHaveBeenCalledWith("d1", { run_audit: true }));
    expect(await screen.findByText(/queued for 1 url/i)).toBeInTheDocument();
  });

  it("surfaces failed discovery honestly", async () => {
    vi.mocked(api.createDiscovery).mockResolvedValue(session("QUEUED"));
    vi.mocked(api.getDiscovery).mockResolvedValue(
      session("FAILED", { error_code: "FETCH_FAILED", error_message: "timeout" })
    );
    render(<WebsiteDiscoveryPanel />);
    fireEvent.change(screen.getByLabelText(/discovery seed url/i), { target: { value: "https://shop.example/" } });
    fireEvent.click(screen.getByRole("button", { name: /discover products/i }));
    expect(await screen.findByText(/FETCH_FAILED: timeout/)).toBeInTheDocument();
  });
});
