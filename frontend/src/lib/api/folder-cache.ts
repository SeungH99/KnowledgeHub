import type { FolderItem } from "./library";

// 이미 읽은 폴더의 짧은 기억. 폴더 하나의 부모 사슬을 읽는 API가 없어(이슈 13) 문서 상세와 ?folder= 열기가 루트부터 찾는데,
// 탐색기가 방금 읽은 폴더로 사슬이 이어지면 요청 없이 답한다. 오래되면(1분) 믿지 않고, 이 화면에서 폴더를 바꾸면(만들기, 이름 바꾸기,
// 옮기기, 지우기) 그 조직의 기억을 모두 버린다. 다른 사람의 변경은 1분 안에는 모를 수 있어 틀린 사슬은 표시에만 쓴다(권한 판정이 아니다).

const TTL_MS = 60_000;
const cache = new Map<string, { folder: FolderItem; at: number }>();
const key = (orgId: string, id: string) => `${orgId}:${id}`;

export function rememberFolders(orgId: string, folders: readonly FolderItem[]): void {
  const at = Date.now();
  for (const folder of folders) cache.set(key(orgId, folder.id), { folder, at });
}

export function clearFolderCache(orgId?: string): void {
  if (!orgId) return cache.clear();
  for (const k of [...cache.keys()]) if (k.startsWith(`${orgId}:`)) cache.delete(k);
}

/** 대상에서 루트까지 모두 기억에 있고 신선하면 [루트, ..., 대상]. 하나라도 없거나 낡았으면 null. */
export function cachedChain(orgId: string, targetId: string): FolderItem[] | null {
  const now = Date.now();
  const chain: FolderItem[] = [];
  for (let at: string | null = targetId, guard = 0; at !== null && guard < 100; guard += 1) {
    const entry = cache.get(key(orgId, at));
    if (!entry || now - entry.at > TTL_MS) return null;
    chain.unshift(entry.folder);
    at = entry.folder.parent_id;
  }
  return chain.length > 0 && chain[0].parent_id === null ? chain : null;
}
