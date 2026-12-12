import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { FORMAT_ICON_NAMES, FormatIcon, ICON_NAMES, Icon } from "./icon";

const svg = (container: HTMLElement) => container.querySelector("svg") as SVGSVGElement;

describe("Icon (DR30: Lucide, 16px, stroke 1.5, currentColor)", () => {
  it("draws a 16px, 1.5 stroke, currentColor icon that screen readers skip", () => {
    const { container } = render(<Icon name="square-pen" />);

    const icon = svg(container);
    expect(icon.getAttribute("width")).toBe("16");
    expect(icon.getAttribute("height")).toBe("16");
    expect(icon.getAttribute("stroke")).toBe("currentColor");
    expect(icon.getAttribute("stroke-width")).toBe("1.5");
    expect(icon.getAttribute("aria-hidden")).toBe("true");
    expect(icon.getAttribute("focusable")).toBe("false");
  });

  it("uses 20px only for the large slots (band and notice icons)", () => {
    const { container } = render(<Icon name="triangle-alert" size="lg" />);

    expect(svg(container).getAttribute("width")).toBe("20");
  });

  it("never lets the icon shrink in a flex row", () => {
    const { container } = render(<Icon name="check" />);

    expect(svg(container).getAttribute("class")).toContain("shrink-0");
  });

  it("spins only when asked, and the spin class respects reduced motion", () => {
    const { container } = render(<Icon name="loader-circle" spin />);

    expect(svg(container).getAttribute("class")).toContain("motion-safe:animate-spin");
  });

  it("knows exactly the Lucide names the DS Icon card lists", () => {
    expect([...ICON_NAMES].sort()).toEqual(
      [
        "message-square", "files", "shield-check", "square-pen", "upload", "file-text", "rotate-cw", "x", "chevron-left",
        "chevron-right", "trash-2", "menu", "panel-left", "chevrons-up-down", "log-out", "external-link", "check",
        "circle-check", "clock", "loader-circle", "circle-x", "triangle-alert", "info", "file-type", "file-pen-line", "file",
        "file-code", "file-spreadsheet", "sheet", "presentation", "folder", "folder-open", "chevron-down", "panel-left-close",
        "pencil-line", "plus", "ellipsis",
      ].sort(),
    );
  });
});

describe("FormatIcon (DR45: one Lucide shape per format, never a color)", () => {
  it.each([
    ["pdf", "file-text"],
    ["docx", "file-type"],
    ["md", "file-pen-line"],
    ["txt", "file"],
    ["html", "file-code"],
    ["xlsx", "file-spreadsheet"],
    ["csv", "sheet"],
    ["pptx", "presentation"],
    ["folder", "folder"],
    ["folder-open", "folder-open"],
  ] as const)("%s draws the %s shape", (format, name) => {
    const { container: format_ } = render(<FormatIcon format={format} />);
    const { container: direct } = render(<Icon name={name} />);

    expect(svg(format_).innerHTML).toBe(svg(direct).innerHTML);
  });

  it("gives all eight formats and the two folder states different shapes", () => {
    const shapes = FORMAT_ICON_NAMES.map((format) => svg(render(<FormatIcon format={format} />).container).innerHTML);

    expect(new Set(shapes).size).toBe(10);
  });

  it("does not paint a format color (color comes from the surrounding text)", () => {
    const { container } = render(<FormatIcon format="pdf" />);

    expect(svg(container).getAttribute("stroke")).toBe("currentColor");
    expect(svg(container).getAttribute("class")).not.toMatch(/text-(red|blue|green|amber)/);
  });
});
