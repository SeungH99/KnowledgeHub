import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ProgressBar } from "./progress-bar";

describe("ProgressBar (DR12)", () => {
  it("is a labelled progressbar with the value as numbers and words", () => {
    render(<ProgressBar label="구매 규정.pdf" value={62} />);

    const bar = screen.getByRole("progressbar", { name: "구매 규정.pdf" });
    expect(bar.getAttribute("aria-valuemin")).toBe("0");
    expect(bar.getAttribute("aria-valuemax")).toBe("100");
    expect(bar.getAttribute("aria-valuenow")).toBe("62");
    expect(bar.getAttribute("aria-valuetext")).toBe("62%, 구매 규정.pdf");
  });

  it("also writes the percentage, hidden from screen readers so it is not read twice", () => {
    render(<ProgressBar label="구매 규정.pdf" value={62} />);

    expect(screen.getByText("62%").getAttribute("aria-hidden")).toBe("true");
  });

  it("fills with slate (never blue), square ends, and animates width only when motion is allowed", () => {
    render(<ProgressBar label="a.pdf" value={30} />);

    const fill = screen.getByRole("progressbar").firstElementChild as HTMLElement;
    expect(fill.className).toContain("bg-slate");
    expect(fill.className).not.toContain("bg-primary");
    expect(fill.className).toContain("motion-safe:transition-[width]");
    expect(fill.style.width).toBe("30%");
    expect(screen.getByRole("progressbar").className).not.toContain("rounded");
  });

  it("clamps the value to 0..100", () => {
    render(<ProgressBar label="a.pdf" value={140} />);

    expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("100");
  });
});
