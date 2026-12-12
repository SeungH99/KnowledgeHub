import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Organization, Role, Session } from "@/lib/api/auth";
import { OrgContext } from "@/components/app-shell/org-shell";
import { AskProvider } from "@/components/ask/use-ask";
import { SessionProvider } from "@/lib/session";
import AccessCheckPage from "./access-check/page";
import AskPage from "./ask/page";
import ConversationPage from "./ask/[conversationId]/page";
import { ExplorerProvider } from "@/components/explorer/use-explorer";
import { UploadProvider } from "@/components/upload/use-uploads";
import DocumentsPage from "./documents/page";
import ViewPage from "./view/[documentId]/page";

let pathname = "";
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), useSearchParams: () => new URLSearchParams(), usePathname: () => pathname, useParams: () => ({ documentId: "d-9" }) }));
afterEach(() => vi.unstubAllGlobals());
vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a>,
}));

const ORG = "11111111-1111-4111-8111-111111111111";
function inOrg(role: Role, page: React.ReactNode) {
  const org: Organization = { id: ORG, name: "새봄유통", role };
  const session: Session = { user_id: "1", user: { display_name: "김서연" }, organizations: [org] };
  return render(<OrgContext.Provider value={{ org, session }}>{page}</OrgContext.Provider>);
}

// 질의 화면의 상태는 /o/{orgId}/ 화면 틀의 AskProvider가 갖는다. 두 주소(/ask, /ask/{id})가 같은 화면을 그리는지만 여기서 본다(동작은 components/ask 시험).
function inAsk(path: string, page: React.ReactNode) {
  pathname = path;
  const detail = { id: "c1", title: "t", updated_at: "x", turns: [{ id: "t1", position: 0, status: "done", question: "발주 전에 어떤 승인이 필요한가요?", scope: null, hidden: false, result: null }] };
  const body = (url: string) =>
    /conversations\/c1\//.test(url) ? detail : url.includes("/auth/session/") ? { user_id: "1", user: { display_name: "김서연" }, organizations: [] } : { results: [], next: null, count: 0, previous: null };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(body(url)), { status: 200 })));
  return inOrg(
    "MEMBER",
    <SessionProvider>
      <AskProvider orgId={ORG} userId="1" role="MEMBER" conversations={{ reload: () => undefined }}>
        {page}
      </AskProvider>
    </SessionProvider>,
  );
}

describe("KH-S03 질의 화면 주소", () => {
  it("shows the product's one-line promise as the focusable page title on /ask", () => {
    inAsk(`/o/${ORG}/ask`, <AskPage />);

    const title = screen.getByRole("heading", { level: 1, name: "내가 볼 수 있는 사내 규정에 근거해 답합니다" });
    expect(title.getAttribute("tabindex")).toBe("-1");
    expect(document.activeElement).toBe(title);
  });

  it("a conversation address opens that conversation on the same screen", async () => {
    inAsk(`/o/${ORG}/ask/c1`, <ConversationPage />);

    expect(await screen.findByRole("heading", { level: 2, name: "발주 전에 어떤 승인이 필요한가요?" })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1 })).toBeTruthy();
  });
});

describe("KH-S04 탐색기 화면(불러오는 동안의 제목)", () => {
  // 폴더를 읽기 전에는 메뉴 이름(ADMIN "문서 관리", MEMBER·DEMO "문서")이 제목이고, 읽으면 현재 폴더 이름으로 바뀐다(explorer-screen.test).
  it.each([
    ["ADMIN", "문서 관리"],
    ["MEMBER", "문서"],
    ["DEMO", "문서"],
  ] as const)("names the screen for a %s while the root folder is loading", (role, title) => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => undefined)));
    inOrg(role, (
      <ExplorerProvider>
        <UploadProvider>
          <DocumentsPage />
        </UploadProvider>
      </ExplorerProvider>
    ));

    expect(screen.getByRole("heading", { level: 1, name: title })).toBeTruthy();
    vi.unstubAllGlobals();
  });
});

describe("KH-S07 자리와 공통 상태(역할 제한, 시연 차단)", () => {
  it("shows the title for an ADMIN", () => {
    inOrg("ADMIN", <AccessCheckPage />);

    expect(screen.getByRole("heading", { level: 1, name: "접근 판정 확인" })).toBeTruthy();
  });

  it("tells a MEMBER, neutrally, that this is for administrators and offers the way back", () => {
    inOrg("MEMBER", <AccessCheckPage />);

    const title = screen.getByRole("heading", { level: 1, name: "이 화면은 관리자만 사용할 수 있습니다." });
    expect(document.activeElement).toBe(title);
    expect(screen.getByText("이 조직에서는 질의 화면에서 문서에 질문할 수 있습니다.")).toBeTruthy();
    const back = screen.getByRole("link", { name: "질의로 돌아가기" });
    expect(back.getAttribute("href")).toBe(`/o/${ORG}/ask`);
    expect(back.className).toContain("bg-primary");
  });

  it("tells a demo visitor that management screens are closed to demo accounts", () => {
    inOrg("DEMO", <AccessCheckPage />);

    expect(screen.getByRole("heading", { level: 1, name: "체험 계정에서는 관리 화면을 사용할 수 없습니다." })).toBeTruthy();
    expect(screen.getByText("질의 화면에서 질문해 보세요. 문서 권한 판정 결과는 평가 리포트에서 볼 수 있습니다.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "질의로 돌아가기" })).toBeTruthy();
  });
});

describe("KH-S10 열람 전용 문서 화면 주소", () => {
  it.each(["ADMIN", "MEMBER", "DEMO"] as const)("opens /view/{documentId} for a %s and asks the view endpoint for that document", async (role) => {
    const asked: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        asked.push(url);
        return new Response(JSON.stringify({ code: "NOT_FOUND", status: 404 }), { status: 404, headers: { "Content-Type": "application/problem+json" } });
      }),
    );
    inOrg(role, <ViewPage />);

    expect(await screen.findByRole("heading", { level: 1, name: "요청한 문서를 열 수 없습니다." })).toBeTruthy();
    expect(asked).toEqual([`/api/v1/organizations/${ORG}/documents/d-9/view/`]);
  });
});
