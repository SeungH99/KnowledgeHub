import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { CitationMarker } from "./citation-marker";

describe("CitationMarker (DR2)", () => {
  it("has a readable name with the document and place, not just a number", () => {
    render(<CitationMarker number={1} label="구매 승인 절차 2쪽" onOpen={() => undefined} />);

    expect(screen.getByRole("button", { name: "출처 1, 구매 승인 절차 2쪽" }).textContent).toBe("1");
  });

  it("is filled and pressed while its source is open, light with a blue border otherwise", () => {
    const { rerender } = render(<CitationMarker number={1} label="구매 승인 절차 2쪽" onOpen={() => undefined} />);
    let marker = screen.getByRole("button");
    expect(marker.getAttribute("aria-pressed")).toBe("false");
    expect(marker.className).toContain("bg-citation-marker-idle-bg");
    expect(marker.className).toContain("border-citation-marker-idle-border");

    rerender(<CitationMarker number={1} label="구매 승인 절차 2쪽" active onOpen={() => undefined} />);
    marker = screen.getByRole("button");
    expect(marker.getAttribute("aria-pressed")).toBe("true");
    expect(marker.className).toContain("bg-citation-marker");
    expect(marker.className).toContain("text-on-primary");
  });

  it("an unverifiable source says so and never names a document", () => {
    render(<CitationMarker number={3} unavailable onOpen={() => undefined} />);

    const marker = screen.getByRole("button", { name: "출처 3, 확인 불가" });
    expect(marker.className).toContain("text-text-muted");
  });

  it("widens the press area to 44px (32px from 1280px) without changing the drawn size", () => {
    render(<CitationMarker number={1} label="x" onOpen={() => undefined} />);

    const names = screen.getByRole("button").className;
    expect(names).toContain("after:h-touch-target");
    expect(names).toContain("xl:after:h-touch-target-dense");
  });

  it("opens with Enter, Space and click", async () => {
    const onOpen = vi.fn();
    const user = userEvent.setup();
    render(<CitationMarker number={1} label="x" onOpen={onOpen} />);

    await user.tab();
    await user.keyboard("{Enter}");
    await user.keyboard(" ");
    await user.click(screen.getByRole("button"));

    expect(onOpen).toHaveBeenCalledTimes(3);
  });
});
