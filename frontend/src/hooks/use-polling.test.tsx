import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { POLL_MS, usePolling } from "./use-polling";

function setVisibility(state: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
  document.dispatchEvent(new Event("visibilitychange"));
}

beforeEach(() => {
  vi.useFakeTimers();
  setVisibility("visible");
});
afterEach(() => {
  vi.useRealTimers();
  setVisibility("visible");
});

describe("usePolling", () => {
  it("runs the callback every 5 seconds while enabled and not before", () => {
    const callback = vi.fn();
    renderHook(() => usePolling(callback, true));
    expect(POLL_MS).toBe(5000);
    vi.advanceTimersByTime(4999);
    expect(callback).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(callback).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(10000);
    expect(callback).toHaveBeenCalledTimes(3);
  });

  it("does not run while disabled and starts when it becomes enabled", () => {
    const callback = vi.fn();
    const { rerender } = renderHook(({ on }) => usePolling(callback, on), { initialProps: { on: false } });
    vi.advanceTimersByTime(20000);
    expect(callback).not.toHaveBeenCalled();
    rerender({ on: true });
    vi.advanceTimersByTime(5000);
    expect(callback).toHaveBeenCalledTimes(1);
  });

  it("pauses while the tab is hidden and reads once right away when it comes back", () => {
    const callback = vi.fn();
    renderHook(() => usePolling(callback, true));
    act(() => setVisibility("hidden"));
    vi.advanceTimersByTime(30000);
    expect(callback).not.toHaveBeenCalled();
    act(() => setVisibility("visible"));
    expect(callback).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(5000);
    expect(callback).toHaveBeenCalledTimes(2);
  });

  it("stops after unmount", () => {
    const callback = vi.fn();
    const { unmount } = renderHook(() => usePolling(callback, true));
    unmount();
    vi.advanceTimersByTime(20000);
    expect(callback).not.toHaveBeenCalled();
  });

  it("does not start a second read while the first one is still on its way", async () => {
    let finish!: () => void;
    const callback = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));
    renderHook(() => usePolling(callback, true));
    vi.advanceTimersByTime(5000);
    vi.advanceTimersByTime(5000);
    expect(callback).toHaveBeenCalledTimes(1);
    finish();
    await vi.advanceTimersByTimeAsync(5000);
    expect(callback).toHaveBeenCalledTimes(2);
  });
});
