import { vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import { installFakeXhr } from "@/lib/api/fake-xhr";
import { clearFolderCache } from "@/lib/api/folder-cache";
import type { DocumentItem, FolderItem, FormatItem } from "@/lib/api/library";
import { EditingState } from "@/components/editor/test-support-editing";
import { UploadState, handleUploadRoutes } from "./test-support-upload";

// 탐색기 시험용 가짜 API(브라우저 fetch 자리). 서버 규칙 중 화면에 보이는 것만 흉내 낸다: 지연 로딩, 이름 충돌, 비어 있지 않은 폴더, 권한.
export const ORG = "a1000000-0000-4000-8000-000000000001";
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const problem = (status: number, code: string, extra: Record<string, unknown> = {}) =>
  new Response(JSON.stringify({ status, code, title: code, detail: "", request_id: "req-1", recovery: "", ...extra }), {
    status,
    headers: { "Content-Type": "application/problem+json" },
  });

export const FORMATS: FormatItem[] = [
  { format: "pdf", label: "PDF", extensions: [".pdf"], edit_grade: "UPLOAD_ONLY", icon_key: "file-text", max_bytes: 25 * 1024 * 1024 },
  { format: "md", label: "마크다운", extensions: [".md"], edit_grade: "SOURCE_TEXT", icon_key: "file-pen-line", max_bytes: 2 * 1024 * 1024 },
  { format: "txt", label: "텍스트", extensions: [".txt"], edit_grade: "SOURCE_TEXT", icon_key: "file", max_bytes: 2 * 1024 * 1024 },
];

export type FakeFolder = { id: string; parent: string | null; name: string; createdBy?: string };
export type FakeDoc = Partial<DocumentItem> & { expired?: boolean } & { id: string; title: string; format: string; folder_id: string; updated_at: string };

export class FakeServer {
  folders: FakeFolder[] = [];
  documents: FakeDoc[] = [];
  requests: { method: string; path: string; body: unknown; key: string | null }[] = [];
  /** 다음 요청 한 건을 이 응답으로 대신한다(실패 흉내). path에 이 문자열이 들어 있고 method가 맞을 때만. */
  overrides: { method: string; includes: string; respond: () => Response | "network"; once: boolean }[] = [];
  /** 요청이 서버에 닿은 뒤 답이 늦게 오는 상황: 풀어 주기 전까지 해당 요청의 답을 보류한다. */
  holds: { method: string; includes: string; gate: Promise<void> }[] = [];
  nextId = 1;
  role: "ADMIN" | "MEMBER" | "DEMO" = "ADMIN";
  adminScope: "ORG_ALL" | "DEPARTMENT" | null = "ORG_ALL";
  userId = "7";
  upload = new UploadState();
  editing = new EditingState();
  /** 올리기 묶음 접수가 열람 범위를 거절한다(DEPARTMENT 관리자 시험). */
  scopeRefusal = false;

  hold(method: string, includes: string): () => void {
    let release = () => undefined as void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    this.holds.push({ method, includes, gate });
    return release;
  }

  fail(method: string, includes: string, respond: () => Response | "network", once = true) {
    this.overrides.push({ method, includes, respond, once });
  }

  private view(folder: FakeFolder): FolderItem {
    const has = this.folders.some((item) => item.parent === folder.id);
    const base = { id: folder.id, parent_id: folder.parent, name: folder.name, has_children: has };
    return this.role === "ADMIN"
      ? { ...base, default_scope: { visibility: "ORG", department_ids: [] }, created_by_user_id: folder.createdBy ?? null }
      : base;
  }

  private isInside(id: string, ancestor: string): boolean {
    for (let at: string | null = id; at; at = this.folders.find((item) => item.id === at)?.parent ?? null) if (at === ancestor) return true;
    return false;
  }

  handle(url: string, init: RequestInit = {}): Response | "network" {
    const method = init.method ?? "GET";
    const [path, query = ""] = url.replace("/api/v1", "").split("?");
    const params = new URLSearchParams(query);
    const body = typeof init.body === "string" ? JSON.parse(init.body) : init.body instanceof FormData ? init.body : undefined;
    const key = new Headers(init.headers).get("Idempotency-Key");
    if (path === "/auth/csrf/") return json({ csrf_token: "t" });
    this.requests.push({ method, path: `${path}${query ? `?${query}` : ""}`, body: body instanceof FormData ? { file: (body.get("file") as File | null)?.name } : body, key });
    const index = this.overrides.findIndex((item) => item.method === method && path.includes(item.includes));
    if (index >= 0) {
      const [hit] = this.overrides.splice(index, 1);
      if (!hit.once) this.overrides.push(hit);
      return hit.respond();
    }
    const page = (results: unknown[]) => json({ count: results.length, next: null, previous: null, results });
    const folderId = /\/folders\/([^/]+)\//.exec(path)?.[1];

    if (path.includes("/conversations/")) return json({ results: [], next: null });
    if (path.endsWith("/formats/")) return page(FORMATS);
    const editingAnswer = this.editing.handle(this, method, path, body);
    if (editingAnswer) return editingAnswer;
    const uploadAnswer = handleUploadRoutes(this, method, path, params, body, key);
    if (uploadAnswer) return uploadAnswer;
    if (path.endsWith("/folders/") && method === "GET") {
      const parent = params.get("parent_id");
      return page(this.folders.filter((item) => item.parent === (parent ?? null)).map((item) => this.view(item)));
    }
    if (path.endsWith("/documents/") && method === "GET") {
      const all = this.documents.filter((item) => item.folder_id === params.get("folder_id"));
      return page(this.role === "ADMIN" ? all.map((item) => ({ can_manage: true, ...item })) : all.map(({ id, title, format, folder_id, updated_at }) => ({ id, title, format, folder_id, updated_at })));
    }
    if (this.role !== "ADMIN") return problem(403, "ROLE_REQUIRED");
    if (path.endsWith("/folders/") && method === "POST") {
      if (this.folders.some((item) => item.parent === body.parent_id && item.name === body.name)) return problem(409, "FOLDER_NAME_CONFLICT");
      const created = { id: `new-${this.nextId++}`, parent: body.parent_id, name: body.name, createdBy: this.userId };
      this.folders.push(created);
      return json(this.view(created), 201);
    }
    const folder = this.folders.find((item) => item.id === folderId);
    if (path.endsWith("/documents/") && method === "POST") {
      const doc: FakeDoc = {
        id: `doc-${this.nextId++}`,
        title: body.title,
        format: body.format,
        folder_id: folderId as string,
        updated_at: "2026-12-12T00:00:00Z",
        lifecycle: "DRAFT",
        active_version: null,
        target_job: null,
        visibility: { type: "ORG", departments: [] },
      };
      this.documents.push(doc);
      return json(doc, 201);
    }
    if (!folder) return problem(404, "NOT_FOUND");
    if (method === "PATCH") {
      if (this.adminScope !== "ORG_ALL" && folder.createdBy !== this.userId) return problem(403, "ROLE_REQUIRED");
      if (this.folders.some((item) => item.parent === folder.parent && item.name === body.name && item.id !== folder.id)) return problem(409, "FOLDER_NAME_CONFLICT");
      folder.name = body.name;
      return json(this.view(folder));
    }
    if (path.endsWith("/move/")) {
      if (this.adminScope !== "ORG_ALL") return problem(403, "ROLE_REQUIRED");
      if (this.isInside(body.new_parent_id, folder.id)) return problem(400, "INVALID_INPUT");
      if (this.folders.some((item) => item.parent === body.new_parent_id && item.name === folder.name)) return problem(409, "FOLDER_NAME_CONFLICT");
      folder.parent = body.new_parent_id;
      return json(this.view(folder));
    }
    if (method === "DELETE") {
      if (this.adminScope !== "ORG_ALL") return problem(403, "ROLE_REQUIRED");
      const child_folder_count = this.folders.filter((item) => item.parent === folder.id).length;
      const document_count = this.documents.filter((item) => item.folder_id === folder.id).length;
      if (child_folder_count || document_count) return problem(409, "FOLDER_NOT_EMPTY", { child_folder_count, document_count });
      this.folders = this.folders.filter((item) => item !== folder);
      return json({ id: folder.id, deleted_at: "2026-12-12T00:00:00Z" });
    }
    return problem(404, "NOT_FOUND");
  }

  install() {
    resetCsrfToken();
    clearFolderCache();
    installFakeXhr(async (call) => {
      const held = this.holds.find((item) => item.method === call.method && call.url.includes(item.includes));
      if (held) await held.gate;
      return this.handle(call.url, { method: call.method, headers: call.headers, body: call.body as BodyInit });
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        const method = init?.method ?? "GET";
        const held = this.holds.find((item) => item.method === method && url.includes(item.includes));
        if (held) {
          // 보류 중에 요청이 취소되면(AbortSignal) 브라우저처럼 AbortError로 끝난다.
          const aborted = new Promise<never>((_, reject) => init?.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError"))));
          await Promise.race([held.gate, aborted]);
        }
        const answer = this.handle(url, init);
        if (answer === "network") throw new TypeError("network");
        return answer;
      }),
    );
  }
}

/** 새봄유통(가상): 루트 > 구매 규정(승인 절차, 양식), 영업 매뉴얼, 빈 폴더. */
export function seededServer(): FakeServer {
  const server = new FakeServer();
  server.folders = [
    { id: "root", parent: null, name: "새봄유통" },
    { id: "purchase", parent: "root", name: "구매 규정", createdBy: "7" },
    { id: "approval", parent: "purchase", name: "승인 절차", createdBy: "7" },
    { id: "forms", parent: "purchase", name: "양식", createdBy: "99" },
    { id: "sales", parent: "root", name: "영업 매뉴얼", createdBy: "99" },
    { id: "empty", parent: "root", name: "빈 폴더", createdBy: "7" },
  ];
  server.documents = [
    {
      id: "d1",
      title: "구매 승인 절차.pdf",
      format: "pdf",
      folder_id: "purchase",
      updated_at: "2026-12-09T00:00:00Z",
      lifecycle: "READY",
      visibility: { type: "DEPARTMENTS", departments: [{ id: "dep1", name: "구매팀" }] },
      active_version: { version_no: 1 },
      target_job: { status: "FAILED", version_no: 2 },
    },
    {
      id: "d2",
      title: "구매 용어집.md",
      format: "md",
      folder_id: "purchase",
      updated_at: "2026-12-08T00:00:00Z",
      lifecycle: "READY",
      visibility: { type: "ORG", departments: [] },
      active_version: { version_no: 3 },
      target_job: { status: "READY", version_no: 3 },
      editing_by: { display_name: "김하늘" },
    },
    { id: "d3", title: "회의록 양식.md", format: "md", folder_id: "purchase", updated_at: "2026-12-09T00:00:00Z", lifecycle: "DRAFT", visibility: { type: "DEPARTMENTS", departments: [{ id: "dep1", name: "구매팀" }] }, active_version: null, target_job: null },
    { id: "d4", title: "발주 체크리스트.txt", format: "txt", folder_id: "purchase", updated_at: "2026-12-09T00:00:00Z", lifecycle: "UPLOAD_PENDING", visibility: { type: "ORG", departments: [] }, active_version: null, target_job: null },
  ];
  return server;
}
