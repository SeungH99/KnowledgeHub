import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import Home from "./page";

describe("Home page", () => {
  it("shows the product name as the page heading", () => {
    render(<Home />);

    expect(screen.getByRole("heading", { level: 1, name: "KnowledgeHub AI" })).toBeTruthy();
  });

  it("shows the one-line introduction from the design system", () => {
    render(<Home />);

    expect(screen.getByText("내가 볼 수 있는 사내 규정에 근거해 답합니다")).toBeTruthy();
  });
});
