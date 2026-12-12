import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Organization, Role, Session } from "@/lib/api/auth";
import { OrgContext } from "@/components/app-shell/org-shell";
import { FakeServer, ORG, seededServer } from "@/components/explorer/test-support";
import { AccessCheckScreen } from "./access-check-screen";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
vi.mock("next/link", () => ({ default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a> }));

let server: FakeServer;

function mount(role: Role = "ADMIN") {
  server.role = role;
  server.install();
  const org: Organization = { id: ORG, name: "새봄유통", role, admin_scope: role === "ADMIN" ? "ORG_ALL" : null };
  const session: Session = { user_id: "7", user: { display_name: "김서연" }, organizations: [org] };
  return render(
    <OrgContext.Provider value={{ org, session }}>
      <AccessCheckScreen />
    </OrgContext.Provider>,
  );
}

beforeEach(() => {
  server = seededServer();
});
afterEach(() => vi.unstubAllGlobals());

const userBox = () => screen.getByRole("combobox", { name: "사용자" });
const documentBox = () => screen.getByRole("combobox", { name: "문서" });
const judge = () => screen.getByRole("button", { name: /판정/ });
const checks = () => server.requests.filter((request) => request.path.includes("/access-check/?"));

async function pick(box: HTMLElement, typed: string, optionName: string) {
  await userEvent.click(box);
  await userEvent.type(box, typed);
  await userEvent.click(await screen.findByRole("option", { name: optionName }));
}

describe("the empty screen (KH-S07)", () => {
  it("names the screen, focuses its title, shows the empty guidance and keeps [판정] unavailable until both are chosen", async () => {
    mount();
    const title = await screen.findByRole("heading", { level: 1, name: "접근 판정 확인" });
    expect(document.activeElement).toBe(title);
    expect(screen.getByText("사용자와 문서를 하나씩 선택하면 판정 결과가 여기에 나옵니다.")).toBeTruthy();
    expect(judge().getAttribute("aria-disabled")).toBe("true");
    await userEvent.click(judge());
    expect(checks()).toHaveLength(0);
  });
});

describe("the pickers (combobox pattern)", () => {
  it("is an editable combobox with a list: aria-controls always set, aria-expanded follows, options carry ids", async () => {
    mount();
    const box = await screen.findByRole("combobox", { name: "사용자" });
    const listId = box.getAttribute("aria-controls");
    expect(listId).toBeTruthy();
    expect(box.getAttribute("aria-expanded")).toBe("false");
    expect(box.getAttribute("aria-autocomplete")).toBe("list");

    await userEvent.click(box);

    expect(box.getAttribute("aria-expanded")).toBe("true");
    const list = await screen.findByRole("listbox", { name: "사용자" });
    expect(list.id).toBe(listId);
    const options = within(list).getAllByRole("option");
    expect(options.map((option) => option.textContent)).toEqual(["김서연", "이영업", "박구매"]);
    expect(new Set(options.map((option) => option.id)).size).toBe(3);
  });

  it("filters by what is typed, moves with the arrow keys using aria-activedescendant, selects with Enter and closes", async () => {
    mount();
    const box = await screen.findByRole("combobox", { name: "사용자" });
    await userEvent.type(box, "영");
    await screen.findByRole("option", { name: "이영업" });
    expect(screen.queryByRole("option", { name: "박구매" })).toBeNull();

    await userEvent.keyboard("{ArrowDown}");
    const active = screen.getByRole("option", { name: "이영업" });
    expect(box.getAttribute("aria-activedescendant")).toBe(active.id);
    expect(document.activeElement).toBe(box);

    await userEvent.keyboard("{Enter}");

    expect((box as HTMLInputElement).value).toBe("이영업");
    expect(box.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("marks the chosen option with a check and bold text, not with color alone", async () => {
    mount();
    await pick(await screen.findByRole("combobox", { name: "사용자" }), "영", "이영업");
    await userEvent.click(userBox());
    const selected = await screen.findByRole("option", { name: "이영업", selected: true });
    expect(selected.className).toContain("font-semibold");
    expect(selected.querySelector("svg")).toBeTruthy();
  });

  it("closes the list with Escape first and clears the input with the second Escape; Tab closes without choosing", async () => {
    mount();
    const box = await screen.findByRole("combobox", { name: "사용자" });
    await userEvent.type(box, "이");
    await screen.findByRole("listbox");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect((box as HTMLInputElement).value).toBe("이");
    await userEvent.keyboard("{Escape}");
    expect((box as HTMLInputElement).value).toBe("");

    await userEvent.type(box, "이");
    await screen.findByRole("listbox");
    await userEvent.tab();
    expect(screen.queryByRole("listbox")).toBeNull();
    expect((box as HTMLInputElement).value).toBe("이");
    expect(judge().getAttribute("aria-disabled")).toBe("true");
  });

  it("says so, politely, when nothing matches", async () => {
    mount();
    await userEvent.type(await screen.findByRole("combobox", { name: "문서" }), "없는 문서");
    expect(await screen.findByText("일치하는 문서가 없습니다.")).toBeTruthy();
    expect(screen.getByText("일치하는 문서가 없습니다.").closest("[role=status]")).toBeTruthy();
  });

  it("only lists what the server returns, so a hidden user or document is never named", async () => {
    server.upload.members = [{ id: "21", display_name: "이영업", role: "MEMBER" }];
    mount();
    await userEvent.click(await screen.findByRole("combobox", { name: "사용자" }));
    expect((await screen.findAllByRole("option")).map((option) => option.textContent)).toEqual(["이영업"]);
  });
});

describe("judging", () => {
  async function chooseBoth() {
    await pick(await screen.findByRole("combobox", { name: "사용자" }), "영", "이영업");
    await pick(documentBox(), "구매 승인", "구매 승인 절차.pdf");
  }

  it("asks for the verdict by the two ids and shows the denial with each reason, the decision time and the focus on the result title", async () => {
    server.upload.verdicts.set("21:d1", { allowed: false, reasons: [true, false, true, true] });
    mount();
    await chooseBoth();

    await userEvent.click(judge());

    const resultTitle = await screen.findByRole("heading", { level: 2, name: "판정 결과" });
    await waitFor(() => expect(document.activeElement).toBe(resultTitle));
    expect(checks()[0].path).toBe("/organizations/" + ORG + "/access-check/?user_id=21&document_id=d1");
    const result = resultTitle.closest("section") as HTMLElement;
    expect(within(result).getByText("거절", { selector: "strong" })).toBeTruthy();
    expect(within(result).getByText(/판정 시각/).textContent).toContain("2026-12-12");
    const rows = within(within(result).getByRole("table")).getAllByRole("row").slice(1).map((row) => [within(row).getByRole("rowheader").textContent, within(row).getAllByRole("cell")[0].textContent]);
    expect(rows).toEqual([
      ["멤버십", "허용"],
      ["부서", "거절"],
      ["삭제", "허용"],
      ["활성 버전", "허용"],
    ]);
    expect(screen.getByText("판정 결과는 거절입니다.")).toBeTruthy();
  });

  it("does not crash on a reason code it does not know: it shows a generic row", async () => {
    mount();
    await chooseBoth();
    server.fail(
      "GET",
      "/access-check/",
      () =>
        new Response(
          JSON.stringify({
            user: { id: "21", display_name: "이영업" },
            document: { id: "d1", title: "구매 승인 절차.pdf" },
            allowed: false,
            reasons: [
              { code: "MEMBERSHIP", passed: true },
              { code: "NEW_RULE", passed: false },
            ],
            decided_at: "2026-12-12T01:31:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
    );

    await userEvent.click(judge());

    const resultTitle = await screen.findByRole("heading", { level: 2, name: "판정 결과" });
    const rows = within(within(resultTitle.closest("section") as HTMLElement).getByRole("table")).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    expect(within(rows[1]).getByRole("rowheader").textContent).toBe("그 밖의 사유");
    expect(within(rows[1]).getAllByRole("cell")[0].textContent).toBe("거절");
    expect(within(rows[1]).queryByText(/NEW_RULE/)).toBeNull();
  });

  it("shows an allowed verdict in the same place with the same table", async () => {
    mount();
    await chooseBoth();
    await userEvent.click(judge());
    const resultTitle = await screen.findByRole("heading", { level: 2, name: "판정 결과" });
    const result = resultTitle.closest("section") as HTMLElement;
    expect(within(result).getByText("허용", { selector: "strong" })).toBeTruthy();
    expect(within(result).getAllByText("허용").length).toBeGreaterThan(1);
    expect(screen.getByText("판정 결과는 허용입니다.")).toBeTruthy();
  });

  it("blocks a second submit while judging and shows it as busy", async () => {
    const release = server.hold("GET", "/access-check/?");
    mount();
    await chooseBoth();
    await userEvent.click(judge());
    await waitFor(() => expect(judge().getAttribute("aria-busy")).toBe("true"));
    await userEvent.click(judge());
    release();
    await screen.findByRole("heading", { level: 2, name: "판정 결과" });
    expect(checks()).toHaveLength(1);
  });

  it("gives an out-of-scope answer the neutral line and nothing about the target", async () => {
    mount();
    await chooseBoth();
    server.fail("GET", "/access-check/", () => new Response(JSON.stringify({ status: 404, code: "NOT_FOUND" }), { status: 404, headers: { "Content-Type": "application/problem+json" } }));
    await userEvent.click(judge());
    const note = await screen.findByText("판정할 수 없는 요청입니다.");
    expect(note.closest("[role=status]")).toBeTruthy();
    expect(screen.getByText("목록에서 사용자와 문서를 다시 선택해 주세요.")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("keeps the chosen user and document and offers [다시 시도] when the verdict could not be read", async () => {
    mount();
    await chooseBoth();
    server.fail("GET", "/access-check/", () => new Response("{}", { status: 500 }));
    await userEvent.click(judge());

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("판정 결과를 불러오지 못했습니다.")).toBeTruthy();
    expect(within(alert).getByText("선택한 사용자와 문서는 그대로 있습니다. 다시 시도해 주세요.")).toBeTruthy();
    expect((userBox() as HTMLInputElement).value).toBe("이영업");
    expect((documentBox() as HTMLInputElement).value).toBe("구매 승인 절차.pdf");

    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
    await screen.findByRole("heading", { level: 2, name: "판정 결과" });
    expect(checks()).toHaveLength(2);
  });

  it("drops a shown verdict when the choice changes, so a stale answer never sits next to a new choice", async () => {
    mount();
    await chooseBoth();
    await userEvent.click(judge());
    await screen.findByRole("heading", { level: 2, name: "판정 결과" });

    await userEvent.clear(userBox());

    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText("거절", { selector: "strong" })).toBeNull();
    expect(screen.getByText("사용자와 문서를 하나씩 선택하면 판정 결과가 여기에 나옵니다.")).toBeTruthy();
  });
});

describe("who can open it", () => {
  it("shows the role limit to a MEMBER and asks for nothing", async () => {
    mount("MEMBER");
    expect(await screen.findByRole("heading", { level: 1, name: "이 화면은 관리자만 사용할 수 있습니다." })).toBeTruthy();
    expect(server.requests.filter((request) => request.path.includes("/access-check/"))).toHaveLength(0);
  });

  it("blocks a demo account with the confirmed line and asks for nothing", async () => {
    mount("DEMO");
    expect(await screen.findByRole("heading", { level: 1, name: "체험 계정에서는 관리 화면을 사용할 수 없습니다." })).toBeTruthy();
    expect(server.requests.filter((request) => request.path.includes("/access-check/"))).toHaveLength(0);
  });
});
