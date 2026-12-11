import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DocStatus } from "./doc-status";

describe("DocStatus (DR13, DR27)", () => {
  it.each([
    ["QUEUED", "새 버전: v3 · 대기", "text-text-secondary"],
    ["RUNNING", "새 버전: v3 · 처리 중", "text-text-secondary"],
    ["READY", "새 버전: v3 · 완료", "text-success"],
    ["FAILED", "새 버전: v3 · 실패", "text-danger-text"],
  ] as const)("%s reads %s", (state, text, color) => {
    const { container } = render(<DocStatus kind="job" version={3} state={state} />);

    const node = screen.getByText(text);
    expect(node.className).toContain(color);
    expect(container.querySelector("svg")).not.toBeNull();
  });

  it("never colors a state blue and always pairs words with an icon", () => {
    const { container } = render(<DocStatus kind="job" version={3} state="RUNNING" />);

    expect(container.innerHTML).not.toMatch(/text-primary|bg-primary/);
    expect(container.querySelector("svg")?.getAttribute("class")).toContain("motion-safe:animate-spin");
  });

  it("failed is also heavier (500) so it is not color alone", () => {
    render(<DocStatus kind="job" version={3} state="FAILED" />);

    expect(screen.getByText("새 버전: v3 · 실패").className).toContain("font-medium");
  });

  it("the search column reads 검색 중: vN, or 검색 버전 없음", () => {
    const { rerender } = render(<DocStatus kind="active" version={2} />);
    expect(screen.getByText("검색 중: v2")).toBeTruthy();

    rerender(<DocStatus kind="active" version={null} />);
    expect(screen.getByText("검색 버전 없음")).toBeTruthy();
  });

  it("uses tabular numbers for versions", () => {
    render(<DocStatus kind="active" version={2} />);

    expect(screen.getByText("검색 중: v2").className).toContain("tabular-nums");
  });
});
