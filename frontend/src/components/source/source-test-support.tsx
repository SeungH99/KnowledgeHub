import { vi } from "vitest";
import type { QueryResult } from "@/lib/api/queries";
import type { ChunkDetail } from "@/lib/api/viewer";

// 출처 패널·열람 화면 시험 공용 도구: 가짜 열람 API(청크, 문서 화면, 정화 HTML, 원문)와 전부 가상인 문서.

export const ORG = "11111111-1111-4111-8111-111111111111";
export const DOC_PDF = "d0000000-0000-4000-8000-000000000001";
export const DOC_MD = "d0000000-0000-4000-8000-000000000002";
export const DOC_TXT = "d0000000-0000-4000-8000-000000000003";
export const VER_PDF = "e0000000-0000-4000-8000-000000000001";
export const VER_MD = "e0000000-0000-4000-8000-000000000002";
export const VER_TXT = "e0000000-0000-4000-8000-000000000003";

export const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": status >= 400 ? "application/problem+json" : "application/json" } });
export const refused = () => json({ code: "NOT_FOUND", status: 404, title: "찾을 수 없습니다", detail: "", request_id: "r" }, 404);

export const PDF_BBOX = { x0: 56, y0: 100, x1: 300, y1: 140 };
const fileUrl = (doc: string, ver: string) => `/api/v1/organizations/${ORG}/documents/${doc}/versions/${ver}/file/`;

export const CHUNKS: Record<string, ChunkDetail> = {
  "k-pdf": {
    chunk_id: "k-pdf",
    document: { id: DOC_PDF, title: "구매 승인 절차", format: "pdf" },
    version: { id: VER_PDF, version_no: 1 },
    locator: { kind: "page", page: 2, para: 1, bbox: PDF_BBOX },
    location_label: "2쪽",
    blocks: [
      { block_index: 0, text: "제3조(사전 승인) 모든 발주는 발주서 발송 전에 요청 부서장의 승인을 받는다.", locator: { kind: "page", page: 2, para: 1, bbox: PDF_BBOX } },
      { block_index: 1, text: "발주 금액이 기준 금액을 초과하면 구매팀장의 검토를 거친다.", locator: { kind: "page", page: 2, para: 2, bbox: { x0: 56, y0: 150, x1: 300, y1: 180 } } },
    ],
    file_url: fileUrl(DOC_PDF, VER_PDF),
  },
  "k-md": {
    chunk_id: "k-md",
    document: { id: DOC_MD, title: "거래처 관리 매뉴얼", format: "md" },
    version: { id: VER_MD, version_no: 2 },
    locator: { kind: "heading", path: ["3. 거래처 등록"], para: 1 },
    location_label: "3. 거래처 등록",
    blocks: [
      { block_index: 0, text: "3. 거래처 등록", locator: { kind: "heading", path: ["3. 거래처 등록"], para: 1 } },
      { block_index: 1, text: "신규 거래처는 등록 신청서와 사업자 등록 서류를 구매팀에 제출한다.", locator: { kind: "heading", path: ["3. 거래처 등록"], para: 2 } },
    ],
    file_url: fileUrl(DOC_MD, VER_MD),
  },
  "k-txt": {
    chunk_id: "k-txt",
    document: { id: DOC_TXT, title: "경비 지침", format: "txt" },
    version: { id: VER_TXT, version_no: 1 },
    locator: { kind: "line", start: 14, end: 15 },
    location_label: "14~15줄",
    blocks: [{ block_index: 0, text: "출장비는 출장 종료 후 정산한다.\n영수증은 정산 신청서에 첨부한다.", locator: { kind: "line", start: 14, end: 15 } }],
    file_url: fileUrl(DOC_TXT, VER_TXT),
  },
};

export const citation = (id: string, chunk: ChunkDetail) => ({
  id,
  chunk_id: chunk.chunk_id,
  document: { id: chunk.document.id, title: chunk.document.title },
  version: chunk.version,
  locator: chunk.locator,
  location_label: chunk.location_label,
  paragraphs: chunk.blocks.map((block) => ({ block_index: block.block_index, text: block.text })),
  file_url: chunk.file_url,
});

export const RESULT: QueryResult = {
  query_id: "q1",
  status: "answered",
  reason: "GENERATED",
  message: null,
  answer: {
    blocks: [
      { text: "발주서를 보내기 전에 요청 부서의 팀장 승인을 먼저 받아야 합니다.", citation_ids: ["c1"] },
      { text: "신규 거래처는 사업자 서류를 내야 합니다.", citation_ids: ["c2"] },
      { text: "출장비는 종료 후 정산합니다.", citation_ids: ["c3"] },
    ],
  },
  citations: [citation("c1", CHUNKS["k-pdf"]), citation("c2", CHUNKS["k-md"]), citation("c3", CHUNKS["k-txt"])],
  evidence: [],
};

export type ViewerServer = {
  /** 청크 ID -> 응답. 없으면 404(권한 없음과 같은 거절). */
  chunks: Record<string, ChunkDetail | "refused" | "error" | "unauthorized">;
  calls: string[];
};

/** 열람 API 가짜. 호출마다 chunks를 다시 읽으므로 시험이 두 번 여는 사이에 바꿀 수 있다(권한 철회 흉내). */
export function installViewerServer(server: ViewerServer, extra?: (url: string, init: RequestInit) => Response | Promise<Response> | null) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      server.calls.push(`${init.method ?? "GET"} ${url}`);
      const overridden = extra?.(url, init);
      if (overridden) return overridden;
      const chunk = /\/chunks\/([^/]+)\/$/.exec(url);
      if (chunk) {
        const found = server.chunks[decodeURIComponent(chunk[1])];
        if (found === "error") return json({ code: "SERVER_ERROR", status: 500 }, 500);
        if (found === "unauthorized") return json({ code: "AUTH_REQUIRED", status: 401 }, 401);
        return found && found !== "refused" ? json(found) : refused();
      }
      return json({});
    }),
  );
}

export const chunkCalls = (server: ViewerServer) => server.calls.filter((call) => call.includes("/chunks/"));
