import { act, render, screen } from "@testing-library/react";
import { EditorView } from "@codemirror/view";
import { vi } from "vitest";
import type { Organization, Role, Session } from "@/lib/api/auth";
import { OrgContext } from "@/components/app-shell/org-shell";
import { FakeServer, ORG, seededServer, type FakeDoc } from "@/components/explorer/test-support";
import { EditorScreen } from "./editor-screen";

// 편집기 화면 시험 도구: 가짜 서버, 화면 폭, 가짜 시계, CodeMirror 보기 접근.
export { ORG, type FakeDoc };

export const push = vi.fn();
export const replace = vi.fn();
export const MD_BODY = [
  "# 구매 용어집",
  "",
  "| 항목 | 담당 |",
  "| --- | --- |",
  "| 수량 확인 | 요청 부서 |",
  "",
  "승인합니다.[^1]",
  "",
  '<div class="note" onclick="x()">원문 HTML 조각</div>',
  "",
  "[^1]: 구매 승인 절차 4쪽.",
  "",
].join("\r\n");
export const BOM = "\u{feff}";

export const doc = (extra: Partial<FakeDoc> & { id: string }): FakeDoc => ({
  title: "구매 용어집.md",
  format: "md",
  folder_id: "purchase",
  updated_at: "2026-12-12T00:00:00Z",
  lifecycle: "READY",
  visibility: { type: "DEPARTMENTS", departments: [{ id: "dep1", name: "구매팀" }] },
  active_version: { version_no: 3 },
  target_job: { id: "job-1", status: "READY", version_no: 3 },
  ...extra,
});

export type Setup = { server: FakeServer; width: number; adminScope?: Organization["admin_scope"] };
let width = 1440;
let listeners: Array<() => void> = [];

export function viewport(next: number) {
  width = next;
  vi.stubGlobal("matchMedia", (query: string) => {
    const min = Number(/min-width:\s*(\d+)px/.exec(query)?.[1] ?? 0);
    return {
      media: query,
      get matches() {
        return width >= min;
      },
      addEventListener: (_: string, listener: () => void) => listeners.push(listener),
      removeEventListener: (_: string, listener: () => void) => (listeners = listeners.filter((item) => item !== listener)),
    };
  });
}
export const resize = (next: number) =>
  act(() => {
    width = next;
    listeners.forEach((listener) => listener());
  });

export function mount(server: FakeServer, documentId: string, role: Role = "ADMIN", adminScope: Organization["admin_scope"] = "ORG_ALL") {
  server.role = role;
  server.install();
  const org: Organization = { id: ORG, name: "새봄유통", role, admin_scope: role === "ADMIN" ? adminScope : null };
  const session: Session = { user_id: "7", user: { display_name: "김서연" }, organizations: [org] };
  return render(
    <OrgContext.Provider value={{ org, session }}>
      <EditorScreen documentId={documentId} />
    </OrgContext.Provider>,
  );
}

export { seededServer };

/** 대기 중인 요청과 효과를 모두 흘려보낸다(가짜 시계 아래에서 findBy 대신). */
export const settle = async (ms = 0) => {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
};

export const editorView = (): EditorView => {
  const box = screen.getAllByRole("textbox", { hidden: true }).find((element) => element.classList.contains("cm-content"));
  const view = box && EditorView.findFromDOM(box.closest(".cm-editor") as HTMLElement);
  if (!view) throw new Error("편집기를 찾지 못했습니다.");
  return view;
};
export const text = () => editorView().state.sliceDoc(0, editorView().state.doc.length);
/** 사용자가 끝에 글을 이어 쓴 것처럼 바꾼다. */
export const type = (insert: string, at?: number) =>
  act(() => {
    const view = editorView();
    view.dispatch({ changes: { from: at ?? view.state.doc.length, insert }, userEvent: "input.type" });
  });
export const previewHtml = () => (screen.getByTitle("미리보기") as HTMLIFrameElement).srcdoc;
export const requestsTo = (server: FakeServer, method: string, includes: string) => server.requests.filter((item) => item.method === method && item.path.includes(includes));
