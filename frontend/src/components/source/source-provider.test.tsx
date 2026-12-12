import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CitationTarget } from "@/components/ask/answer-view";
import { citation, CHUNKS } from "./source-test-support";
import { navHistory } from "./nav-support";
import { SourceProvider, useSourceController } from "./source-provider";
import { useSourceStatus } from "./source-status";

vi.mock("next/navigation", async () => (await import("./nav-support")).navMock);

const BASE = "/o/org/ask/c-1";
const target = (turnId: string | null, id = "c1", trigger: HTMLElement | null = null): CitationTarget => ({ citation: citation(id, CHUNKS["k-pdf"]), number: 1, turnId, trigger });

function Probe() {
  const source = useSourceController();
  const status = useSourceStatus();
  return (
    <div>
      <span data-testid="current">{source.current ?? "-"}</span>
      <span data-testid="nonce">{source.nonce}</span>
      <span data-testid="active">{String(status.isActive("t1", "c1"))}</span>
      <span data-testid="gone">{String(status.isUnavailable("t1", "c1"))}</span>
      <button onClick={(event) => source.open(target("t1", "c1", event.currentTarget))}>open c1</button>
      <button onClick={() => source.open(target("t1", "c2"))}>open c2</button>
      <button onClick={() => source.open(target(null))}>open without turn</button>
      <button onClick={() => source.close()}>close</button>
      <button onClick={() => source.report("t1", "c1", false)}>report gone</button>
      <button onClick={() => source.report("t1", "c1", true)}>report ok</button>
      <button onClick={() => source.clearInvalid()}>clear</button>
    </div>
  );
}
const mount = (scope = "org:7") => render(<SourceProvider scope={scope}><Probe /></SourceProvider>);
const current = () => screen.getByTestId("current").textContent;

beforeEach(() => {
  navHistory.push.mockClear();
  navHistory.replace.mockClear();
  navHistory.reset(`${BASE}?folder=f1`);
});
afterEach(() => vi.restoreAllMocks());

describe("출처 패널 주소 (DR21: 열림은 주소에 남아 뒤로 가기로 닫힌다)", () => {
  it("opening pushes ?source={turnId}.{citationId} and keeps the other query", async () => {
    mount();
    await userEvent.click(screen.getByText("open c1"));

    expect(navHistory.push).toHaveBeenCalledTimes(1);
    const url = new URL(navHistory.url, "http://x");
    expect(url.pathname).toBe(BASE);
    expect(url.searchParams.get("source")).toBe("t1.c1");
    expect(url.searchParams.get("folder")).toBe("f1");
    expect(current()).toBe("t1.c1");
    expect(screen.getByTestId("active").textContent).toBe("true");
  });

  it("switching to another source while open replaces the entry, so one back closes the panel", async () => {
    mount();
    await userEvent.click(screen.getByText("open c1"));
    await userEvent.click(screen.getByText("open c2"));

    expect(navHistory.push).toHaveBeenCalledTimes(1);
    expect(navHistory.replace).toHaveBeenCalledTimes(1);
    expect(current()).toBe("t1.c2");
    act(() => navHistory.back());
    expect(current()).toBe("-");
  });

  it("opens nothing for a citation of a turn the server has not named yet", async () => {
    mount();
    await userEvent.click(screen.getByText("open without turn"));
    expect(navHistory.push).not.toHaveBeenCalled();
  });

  it("closing goes back one entry when this screen pushed it, which keeps the conversation scroll as it was", async () => {
    mount();
    await userEvent.click(screen.getByText("open c1"));
    await userEvent.click(screen.getByText("close"));

    expect(current()).toBe("-");
    expect(navHistory.replace).not.toHaveBeenCalled();
    expect(navHistory.url).toBe(`${BASE}?folder=f1`);
    expect(navHistory.length).toBe(2); // 앞으로 가기 기록은 남지만 현재 주소는 열기 전과 같다
  });

  it("closing a panel that was opened by a link drops only the query with a replace, never a push", async () => {
    navHistory.reset(`${BASE}?source=t1.c1`);
    mount();
    expect(current()).toBe("t1.c1");

    await userEvent.click(screen.getByText("close"));

    expect(navHistory.replace).toHaveBeenCalledTimes(1);
    expect(navHistory.url).toBe(BASE);
    expect(navHistory.push).not.toHaveBeenCalled();
  });

  it("after the user pressed back, the next close does not go back again", async () => {
    mount();
    await userEvent.click(screen.getByText("open c1"));
    act(() => navHistory.back());
    navHistory.reset(`${BASE}?source=t1.c1`); // 앞으로 가기로 다시 열린 주소
    await userEvent.click(screen.getByText("close"));
    expect(navHistory.replace).toHaveBeenCalledTimes(1);
  });

  it("clearInvalid removes a source that cannot be resolved without touching the rest", async () => {
    navHistory.reset(`${BASE}?folder=f1&source=nope.c9`);
    mount();
    await userEvent.click(screen.getByText("clear"));

    expect(navHistory.replace).toHaveBeenCalledTimes(1);
    expect(navHistory.url).toBe(`${BASE}?folder=f1`);
  });

  it("opening the same source again asks the panel to read it again (nonce) without a new entry", async () => {
    mount();
    await userEvent.click(screen.getByText("open c1"));
    const before = Number(screen.getByTestId("nonce").textContent);
    await userEvent.click(screen.getByText("open c1"));

    expect(Number(screen.getByTestId("nonce").textContent)).toBe(before + 1);
    expect(navHistory.push).toHaveBeenCalledTimes(1);
  });
});

describe("확인 불가 출처 (DR9)", () => {
  it("remembers a source that could not be confirmed and forgets it when it can be again", async () => {
    mount();
    await userEvent.click(screen.getByText("report gone"));
    expect(screen.getByTestId("gone").textContent).toBe("true");

    await userEvent.click(screen.getByText("report ok"));
    expect(screen.getByTestId("gone").textContent).toBe("false");
  });

  it("forgets everything when the organization or user changes", async () => {
    const view = mount("org:7");
    await userEvent.click(screen.getByText("report gone"));
    expect(screen.getByTestId("gone").textContent).toBe("true");

    view.rerender(<SourceProvider scope="org:8"><Probe /></SourceProvider>);
    expect(screen.getByTestId("gone").textContent).toBe("false");
  });
});
