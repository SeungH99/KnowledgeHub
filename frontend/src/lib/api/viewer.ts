import { API_BASE, ApiError, apiRequest, apiText } from "./client";

// 열람 API(API 명세서 5절, KH-S06·S10): 인용 청크, 문서 화면, 정화 HTML. 모든 응답은 서버가 `Cache-Control: no-store, private`로 내고 요청마다 판정하므로
// 화면도 브라우저 캐시를 쓰지 않는다(`cache: "no-store"`). 여기서 받은 값은 화면 상태에만 두고 SWR이나 전역 캐시에 넣지 않는다.

export type ChunkBlock = { block_index: number; text: string; locator: Record<string, unknown> };
export type ChunkDetail = {
  chunk_id: string;
  document: { id: string; title: string; format: string };
  version: { id: string; version_no: number };
  /** 첫 블록의 위치. */
  locator: Record<string, unknown>;
  location_label: string;
  blocks: ChunkBlock[];
  /** PDF 원본(`file/`, Range). */
  file_url: string;
};

export type ViewerKind = "pdfjs" | "html" | "table_html" | (string & {});
export type ViewNotice = { cited_version_no: number; current_version_no: number; message: string };
export type DocumentView = {
  document: { id: string; title: string; format: string };
  /** 항상 지금 활성 버전. */
  version: { id: string; version_no: number };
  viewer: ViewerKind;
  content_url: string;
  notice: ViewNotice | null;
};

const orgPath = (orgId: string) => `/organizations/${orgId}`;

export function fetchChunk(orgId: string, chunkId: string, signal?: AbortSignal): Promise<ChunkDetail> {
  return apiRequest<ChunkDetail>(`${orgPath(orgId)}/chunks/${encodeURIComponent(chunkId)}/`, { signal, noStore: true });
}

/** `versionId`는 인용한 버전이다. 활성 버전과 다르면 서버가 `notice`를 준다(확장 D67). */
export function fetchDocumentView(orgId: string, documentId: string, versionId?: string | null, signal?: AbortSignal): Promise<DocumentView> {
  const query = versionId ? `?version_id=${encodeURIComponent(versionId)}` : "";
  return apiRequest<DocumentView>(`${orgPath(orgId)}/documents/${encodeURIComponent(documentId)}/view/${query}`, { signal, noStore: true });
}

/** `content_url`은 서버가 준 같은 오리진 경로다. 이 API 밖을 가리키면 읽지 않는다(정화 HTML을 다른 곳에서 받지 않는다). */
export function fetchViewContent(contentUrl: string, signal?: AbortSignal): Promise<string> {
  const prefix = `${API_BASE}/`;
  if (!contentUrl.startsWith(prefix) || contentUrl.includes("..") || contentUrl.includes("//", 1) || contentUrl.includes("\\")) {
    return Promise.reject(new Error("content_url이 이 API 밖입니다."));
  }
  return apiText(contentUrl.slice(API_BASE.length), { signal });
}

/** 접근 거절. 없는·권한 없는·지운·저장 전·옛 버전 청크가 모두 같은 404라 이유를 가르지 않는다(확장 D57). */
export function isRefusal(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}
