import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { InlineAlert, StatePanel } from "./inline-alert";

describe("InlineAlert", () => {
  it("danger: announces itself as an alert, with a bold first line and a body line", () => {
    render(
      <InlineAlert variant="danger" title="로그인하지 못했습니다.">
        로그인 ID와 비밀번호를 확인한 뒤 다시 입력해 주세요.
      </InlineAlert>,
    );

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("로그인하지 못했습니다.");
    expect(alert.textContent).toContain("로그인 ID와 비밀번호를 확인한 뒤 다시 입력해 주세요.");
    expect(alert.className).toContain("bg-danger-bg");
    expect(alert.className).toContain("text-danger-text");
    expect(screen.getByText("로그인하지 못했습니다.").tagName).toBe("STRONG");
  });

  it("danger band always carries an icon next to the words (state color never stands alone)", () => {
    const { container } = render(<InlineAlert variant="danger" title="실패" />);

    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("info: a neutral polite status, not an alert, with info colors (not red, not blue)", () => {
    render(<InlineAlert variant="info" title="선택한 조직을 더 이상 사용할 수 없습니다." />);

    const status = screen.getByRole("status");
    expect(status.className).toContain("bg-info-bg");
    expect(status.className).toContain("text-info-text");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("success: a polite status on a surface with a border", () => {
    render(<InlineAlert variant="success" title="완료" />);

    expect(screen.getByRole("status").className).toContain("text-success");
  });

  it("when focus is moved to it, uses tabindex -1 and aria-labelledby instead of role=alert (so it is not read twice)", () => {
    render(<InlineAlert variant="danger" title="서버에 연결하지 못했습니다." focusOnMount />);

    const band = screen.getByText("서버에 연결하지 못했습니다.").closest("[tabindex]") as HTMLElement;
    expect(band.getAttribute("tabindex")).toBe("-1");
    expect(band.getAttribute("role")).toBeNull();
    expect(band.getAttribute("aria-labelledby")).toBe(screen.getByText("서버에 연결하지 못했습니다.").id);
    expect(document.activeElement).toBe(band);
  });

  it("does not steal focus unless asked", () => {
    render(<InlineAlert variant="danger" title="실패" />);

    expect(document.activeElement).toBe(document.body);
  });
});

describe("StatePanel (역할 제한, 시연 차단)", () => {
  it("is a whole-screen neutral state: focusable h1, description and one action", () => {
    render(
      <StatePanel title="이 화면은 관리자만 사용할 수 있습니다." action={<a href="/o/1/ask">질의로 돌아가기</a>}>
        이 조직에서는 질의 화면에서 문서에 질문할 수 있습니다.
      </StatePanel>,
    );

    const heading = screen.getByRole("heading", { level: 1, name: "이 화면은 관리자만 사용할 수 있습니다." });
    expect(heading.getAttribute("tabindex")).toBe("-1");
    expect(screen.getByText("이 조직에서는 질의 화면에서 문서에 질문할 수 있습니다.").className).toContain("text-text-secondary");
    expect(screen.getByRole("link", { name: "질의로 돌아가기" })).toBeTruthy();
  });
});
