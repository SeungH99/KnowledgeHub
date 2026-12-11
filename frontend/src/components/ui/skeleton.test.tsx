import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Skeleton } from "./skeleton";

describe("Skeleton", () => {
  it("is a hidden surface-muted bar that pulses only when motion is allowed", () => {
    const { container } = render(<Skeleton className="w-2/5" />);

    const bar = container.firstElementChild as HTMLElement;
    expect(bar.getAttribute("aria-hidden")).toBe("true");
    expect(bar.className).toContain("bg-surface-muted");
    expect(bar.className).toContain("motion-safe:animate-skeleton");
    expect(bar.className).toContain("w-2/5");
  });
});
