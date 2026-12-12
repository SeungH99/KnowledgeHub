import { render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { OrgContext } from "@/components/app-shell/org-shell";
import type { AskTurn } from "@/components/ask/ask-model";
import { ViewerScreen } from "@/components/viewer/viewer-screen";
import type { Organization, Role, Session } from "@/lib/api/auth";
import { resetCsrfToken } from "@/lib/api/client";
import type { ChunkDetail, DocumentView } from "@/lib/api/viewer";
import { resolveSource } from "./source-model";
import { SourcePanel } from "./source-panel";
import { CHUNKS, ORG, RESULT, citation, json, refused } from "./source-test-support";
import type { QueryResult } from "@/lib/api/queries";

// 완료 조건 "ACL 행렬 x 뷰어·패널 일치": 같은 계정이 같은 문서를 패널(chunks)과 열람 화면(view)에서 열면 둘의 결과가 같아야 한다.
// 허용이면 내용, 거절이면 이유와 상관없이 같은 상태. 가짜 서버의 판정은 하나의 함수(allowed)이고 두 경로가 같은 함수를 쓴다(서버의 `allowed_documents` 한 곳과 같은 구조).

vi.mock("next/link", () => ({ default: ({ href, children, ...props }: { href: string; children: ReactNode }) => <a href={href} {...props}>{children}</a> }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(), useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/x" }));
vi.mock("@/lib/pdf/pdf-document", () => ({ openPdf: vi.fn(async () => ({ numPages: 3, renderPage: vi.fn(async () => ({ width: 595, height: 842, scale: 1, naturalWidth: 595, naturalHeight: 842 })), destroy: vi.fn(async () => undefined) })) }));

type Account = { name: string; role: Role; departments: string[] };
type Doc = { key: string; chunk: ChunkDetail; visibility: "ORG" | "DEPARTMENT"; department: string | null; state: "READY" | "DELETED" | "DRAFT" };

const ACCOUNTS: Account[] = [
  { name: "ADMIN ORG_ALL(구매팀 소속)", role: "ADMIN", departments: ["구매팀"] },
  { name: "ADMIN DEPARTMENT(영업팀)", role: "ADMIN", departments: ["영업팀"] },
  { name: "MEMBER 구매팀", role: "MEMBER", departments: ["구매팀"] },
  { name: "MEMBER 영업팀", role: "MEMBER", departments: ["영업팀"] },
  { name: "DEMO 영업팀", role: "DEMO", departments: ["영업팀"] },
];
const DOCS: Doc[] = [
  { key: "ORG 문서", chunk: CHUNKS["k-pdf"], visibility: "ORG", department: null, state: "READY" },
  { key: "구매팀 문서", chunk: CHUNKS["k-md"], visibility: "DEPARTMENT", department: "구매팀", state: "READY" },
  { key: "지운 문서", chunk: CHUNKS["k-txt"], visibility: "ORG", department: null, state: "DELETED" },
];

/** 열람 ACL 한 곳: 지운·저장 전 문서는 누구에게나 거절, ORG는 모두, 부서 문서는 그 부서 소속만(관리 역할과 상관없다, ADMIN도 읽는 사람). */
const allowed = (account: Account, doc: Doc) => doc.state === "READY" && (doc.visibility === "ORG" || (doc.department !== null && account.departments.includes(doc.department)));

let account: Account;
beforeEach(() => {
  resetCsrfToken();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const chunk = /\/chunks\/([^/]+)\/$/.exec(url);
      if (chunk) {
        const doc = DOCS.find((item) => item.chunk.chunk_id === decodeURIComponent(chunk[1]));
        return doc && allowed(account, doc) ? json(doc.chunk) : refused();
      }
      const view = /\/documents\/([^/]+)\/view\/(\?.*)?$/.exec(url);
      if (view) {
        const doc = DOCS.find((item) => item.chunk.document.id === view[1]);
        if (!doc || !allowed(account, doc)) return refused();
        const body: DocumentView = {
          document: doc.chunk.document,
          version: doc.chunk.version,
          viewer: doc.chunk.document.format === "pdf" ? "pdfjs" : "html",
          content_url: `/api/v1/organizations/${ORG}/documents/${view[1]}/view/content/`,
          notice: null,
        };
        return json(body);
      }
      if (/\/view\/content\/$/.test(url)) return new Response("<p>본문</p>", { status: 200 });
      return json({});
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

function panelFor(doc: Doc) {
  const result: QueryResult = { ...RESULT, answer: { blocks: [{ text: "답변 문장입니다.", citation_ids: ["c9"] }] }, citations: [citation("c9", doc.chunk)] };
  const turn: AskTurn = { key: "t1", turnId: "t1", question: "q", scope: { kind: "none" }, resend: { question: "q" }, scopeFolderId: null, body: { kind: "done", result, live: false } };
  return resolveSource([turn], "t1.c9")!;
}

async function panelOutcome(doc: Doc): Promise<"content" | "refused"> {
  const view = render(<SourcePanel orgId={ORG} source={panelFor(doc)} nonce={0} onGo={() => undefined} onClose={() => undefined} onAvailability={() => undefined} />);
  const outcome = await waitFor(() => {
    if (screen.queryByText("이 근거는 지금 확인할 수 없습니다")) return "refused" as const;
    if (document.querySelector("[data-evidence]")) return "content" as const;
    throw new Error("아직 읽는 중");
  });
  if (outcome === "refused") {
    // 거절이면 문서 이름도 본문도 단추도 없다.
    expect(screen.queryByText(doc.chunk.document.title)).toBeNull();
    expect(document.querySelector("[data-evidence]")).toBeNull();
    expect(screen.queryByRole("link", { name: "문서 화면에서 열기" })).toBeNull();
    expect(screen.queryByRole("button", { name: "원문 열기" })).toBeNull();
  }
  view.unmount();
  return outcome;
}

async function viewerOutcome(doc: Doc, role: Role): Promise<"content" | "refused"> {
  const org: Organization = { id: ORG, name: "새봄유통", role };
  const session: Session = { user_id: "1", user: { display_name: "김서연" }, organizations: [org] };
  const view = render(
    <OrgContext.Provider value={{ org, session }}>
      <ViewerScreen documentId={doc.chunk.document.id} />
    </OrgContext.Provider>,
  );
  const outcome = await waitFor(() => {
    if (screen.queryByRole("heading", { level: 1, name: "요청한 문서를 열 수 없습니다." })) return "refused" as const;
    if (screen.queryByRole("heading", { level: 1, name: doc.chunk.document.title })) return "content" as const;
    throw new Error("아직 읽는 중");
  });
  if (outcome === "refused") expect(screen.queryByText(doc.chunk.document.title)).toBeNull();
  view.unmount();
  return outcome;
}

describe("ACL 행렬 x 출처 패널 x 열람 화면", () => {
  const cells = ACCOUNTS.flatMap((acct) => DOCS.map((doc) => ({ acct, doc })));

  it.each(cells.map(({ acct, doc }) => [acct.name, doc.key, acct, doc] as const))("%s opens %s: the panel and the viewer give the same, expected result", async (_name, _key, acct, doc) => {
    account = acct;
    const expected = allowed(acct, doc) ? "content" : "refused";

    expect(await panelOutcome(doc)).toBe(expected);
    expect(await viewerOutcome(doc, acct.role)).toBe(expected);
  });

  it("gives every denied cell the very same refusal in the viewer: not a word of the name, the kind of reason or the department", async () => {
    const seen = new Set<string>();
    for (const { acct, doc } of cells) {
      if (allowed(acct, doc)) continue;
      account = acct;
      const org: Organization = { id: ORG, name: "새봄유통", role: acct.role };
      const session: Session = { user_id: "1", user: { display_name: "김서연" }, organizations: [org] };
      const view = render(
        <OrgContext.Provider value={{ org, session }}>
          <ViewerScreen documentId={doc.chunk.document.id} />
        </OrgContext.Provider>,
      );
      const heading = await screen.findByRole("heading", { level: 1, name: "요청한 문서를 열 수 없습니다." });
      seen.add(heading.parentElement!.innerHTML);
      view.unmount();
    }
    expect(seen.size).toBe(1);
  });
});
