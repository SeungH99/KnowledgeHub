import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { RadioGroup } from "./radio-group";

const options = [
  { value: "DEPARTMENT", label: "구매팀 (폴더 기본값)", description: "구매팀 구성원이 볼 수 있습니다." },
  { value: "ORG_ALL", label: "조직 전체" },
];

function Example({ error }: { error?: string }) {
  const [value, setValue] = useState<string | null>("DEPARTMENT");
  return <RadioGroup legend="열람 범위" name="scope" options={options} value={value} onChange={setValue} error={error} />;
}

describe("RadioGroup (fieldset + legend)", () => {
  it("is a named group of native radios", () => {
    render(<Example />);

    expect(screen.getByRole("group", { name: "열람 범위" })).toBeTruthy();
    expect(screen.getAllByRole("radio")).toHaveLength(2);
    expect((screen.getByRole("radio", { name: /구매팀/ }) as HTMLInputElement).checked).toBe(true);
  });

  it("lets the whole 44px row choose, and arrows move and select", async () => {
    const user = userEvent.setup();
    render(<Example />);

    await user.click(screen.getByText("조직 전체"));
    expect((screen.getByRole("radio", { name: "조직 전체" }) as HTMLInputElement).checked).toBe(true);
    await user.keyboard("{ArrowUp}");
    expect((screen.getByRole("radio", { name: /구매팀/ }) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByText("조직 전체").closest("label")?.className).toContain("min-h-touch-target");
  });

  it("connects each option's one-line result to its radio", () => {
    render(<Example />);

    const radio = screen.getByRole("radio", { name: /구매팀/ });
    expect(radio.getAttribute("aria-describedby")).toBe(screen.getByText("구매팀 구성원이 볼 수 있습니다.").id);
  });

  it("marks the choice with the text color, not blue", () => {
    render(<Example />);

    const radio = screen.getByRole("radio", { name: /구매팀/ });
    expect(radio.className).toContain("checked:border-2");
    expect(radio.className).toContain("checked:border-text");
    expect(radio.className).not.toContain("primary");
  });

  it("shows an error under the legend and ties it to the group and every radio", () => {
    render(<Example error="열람 범위를 고르세요." />);

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("열람 범위를 고르세요.");
    expect(screen.getByRole("group").getAttribute("aria-describedby")).toContain(alert.id);
    for (const radio of screen.getAllByRole("radio")) expect(radio.getAttribute("aria-invalid")).toBe("true");
  });
});
