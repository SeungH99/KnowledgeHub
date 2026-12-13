import { afterEach, describe, expect, it, vi } from "vitest";
import { registerLeaveGuard, runLeaveGuard } from "./leave-guard";

// 화면 하나가 "떠나기 전에 먼저 할 일"(편집기의 임시 저장 비우기와 확인)을 등록하고, 링크가 아닌 이동(트리의 폴더 단추 등)도 그 규칙을 거치게 한다.
let unregister: (() => void) | null = null;
afterEach(() => unregister?.());

describe("leave guard", () => {
  it("does nothing when no screen registered a guard", () => {
    const go = vi.fn();
    expect(runLeaveGuard("/a", go)).toBe(false);
    expect(go).not.toHaveBeenCalled();
  });

  it("hands the destination and the way to go to the guard, and reports that it took over", () => {
    const guard = vi.fn(() => true);
    unregister = registerLeaveGuard(guard);
    const go = vi.fn();
    expect(runLeaveGuard("/a?x=1", go)).toBe(true);
    expect(guard).toHaveBeenCalledWith("/a?x=1", go);
    expect(go).not.toHaveBeenCalled();
  });

  it("lets the caller go on its own when the guard has nothing to say", () => {
    unregister = registerLeaveGuard(() => false);
    expect(runLeaveGuard("/a", vi.fn())).toBe(false);
  });

  it("forgets the guard when it is unregistered, and an old unregister does not remove a newer guard", () => {
    const first = registerLeaveGuard(() => true);
    const second = registerLeaveGuard(() => true);
    unregister = second;
    first();
    expect(runLeaveGuard("/a", vi.fn())).toBe(true);
    second();
    expect(runLeaveGuard("/a", vi.fn())).toBe(false);
  });
});
