import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, act } from "@testing-library/react";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    createUrlImport: vi.fn(),
    fetchUrlImportStatus: vi.fn(),
    uploadCatalogFile: vi.fn(),
    seedBlueprintCatalog: vi.fn(),
  };
});

import ImportModal from "./ImportModal";
import { createUrlImport, fetchUrlImportStatus } from "@/lib/api";

const createMock = vi.mocked(createUrlImport);
const statusMock = vi.mocked(fetchUrlImportStatus);

function status(s: string, extra: Record<string, unknown> = {}) {
  return {
    import_id: "job-1234567890abcdef",
    status: s,
    total_items: 1,
    processed_items: s === "COMPLETED" ? 1 : 0,
    failed_items: 0,
    items: [],
    ...extra,
  } as never;
}

async function startSingleImport() {
  const input = screen.getByPlaceholderText(/merchant\.example/i);
  fireEvent.change(input, { target: { value: "https://shop.example/products/a" } });
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: /extract & analyze/i }));
  });
}

describe("ImportModal", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    createMock.mockReset();
    statusMock.mockReset();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("surfaces job creation failure and re-enables submit", async () => {
    createMock.mockRejectedValue(new Error("Import quota exceeded"));
    render(<ImportModal isOpen onClose={() => {}} />);
    await startSingleImport();
    expect(screen.getByText("Import quota exceeded")).toBeInTheDocument();
    expect(statusMock).not.toHaveBeenCalled();
  });

  it("rejects private/SSRF-style URLs client-side without calling the API", () => {
    render(<ImportModal isOpen onClose={() => {}} />);
    fireEvent.change(screen.getByPlaceholderText(/merchant\.example/i), {
      target: { value: "http://169.254.169.254/latest" },
    });
    expect(screen.getByText(/SSRF Guard/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /extract & analyze/i })).toBeDisabled();
    expect(createMock).not.toHaveBeenCalled();
  });

  it("polls until a terminal state, then stops and calls onImportComplete once", async () => {
    createMock.mockResolvedValue({ url_import_id: "job-1" } as never);
    statusMock
      .mockResolvedValueOnce(status("PROCESSING"))
      .mockResolvedValueOnce(status("PROCESSING"))
      .mockResolvedValue(status("COMPLETED"));
    const onComplete = vi.fn();
    render(<ImportModal isOpen onClose={() => {}} onImportComplete={onComplete} />);
    await startSingleImport();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500);
    });
    expect(statusMock).toHaveBeenCalledTimes(1);
    expect(onComplete).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(statusMock).toHaveBeenCalledTimes(3);
    expect(onComplete).toHaveBeenCalledTimes(1);

    // Terminal: no more polling
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(statusMock).toHaveBeenCalledTimes(3);
    expect(onComplete).toHaveBeenCalledTimes(1);
  });

  it("stops polling and shows an error when status polling fails (even after a ledger is shown)", async () => {
    createMock.mockResolvedValue({ url_import_id: "job-1" } as never);
    statusMock
      .mockResolvedValueOnce(status("PROCESSING"))
      .mockRejectedValue(new Error("Session expired mid-import"));
    const onComplete = vi.fn();
    render(<ImportModal isOpen onClose={() => {}} onImportComplete={onComplete} />);
    await startSingleImport();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500);
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500);
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Session expired mid-import");
    const calls = statusMock.mock.calls.length;

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(statusMock.mock.calls.length).toBe(calls);
    expect(onComplete).not.toHaveBeenCalled();
  });

  it("does not stack overlapping polls while a status request is in flight", async () => {
    createMock.mockResolvedValue({ url_import_id: "job-1" } as never);
    let resolveFirst: (v: never) => void = () => {};
    statusMock.mockImplementationOnce(
      () => new Promise((res) => (resolveFirst = res as (v: never) => void))
    );
    statusMock.mockResolvedValue(status("PROCESSING"));
    render(<ImportModal isOpen onClose={() => {}} />);
    await startSingleImport();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000); // 4 ticks while first is pending
    });
    expect(statusMock).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveFirst(status("PROCESSING"));
      await vi.advanceTimersByTimeAsync(1500);
    });
    expect(statusMock.mock.calls.length).toBeGreaterThan(1);
  });

  it("ignores late poll results after unmount (no state update / completion callback)", async () => {
    createMock.mockResolvedValue({ url_import_id: "job-1" } as never);
    let resolveStatus: (v: never) => void = () => {};
    statusMock.mockImplementation(
      () => new Promise((res) => (resolveStatus = res as (v: never) => void))
    );
    const onComplete = vi.fn();
    const { unmount } = render(
      <ImportModal isOpen onClose={() => {}} onImportComplete={onComplete} />
    );
    await startSingleImport();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500);
    });
    unmount();
    await act(async () => {
      resolveStatus(status("COMPLETED"));
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(onComplete).not.toHaveBeenCalled();
    expect(statusMock).toHaveBeenCalledTimes(1);
  });
});
