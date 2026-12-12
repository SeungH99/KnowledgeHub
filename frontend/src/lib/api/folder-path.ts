import { fetchFolders, type FolderItem } from "./library";

// 폴더 하나의 부모 사슬을 읽는 API가 없다(이슈 13 "구현 반영"). 그래서 루트에서 한 단계씩 내려가며 찾는다(너비 우선).
// 새로고침 뒤 문서 상세의 "← 문서 목록"이 그 폴더를 열고, 상세가 폴더 위치("구매 규정 / 승인")를 보이는 데 쓴다.

const MAX_READS = 200;

export type FolderChain = { chain: FolderItem[]; childrenByParent: Map<string, FolderItem[]> };

export async function findFolderChain(orgId: string, targetId: string, signal?: AbortSignal): Promise<FolderChain | null> {
  const [root] = await fetchFolders(orgId, null, signal);
  if (!root) return null;
  const childrenByParent = new Map<string, FolderItem[]>();
  if (root.id === targetId) return { chain: [root], childrenByParent };
  let level: FolderItem[][] = [[root]];
  for (let reads = 0; level.length > 0 && reads < MAX_READS; ) {
    const next: FolderItem[][] = [];
    for (const chain of level) {
      const tail = chain[chain.length - 1];
      if (!tail.has_children) continue;
      reads += 1;
      const children = await fetchFolders(orgId, tail.id, signal);
      childrenByParent.set(tail.id, children);
      for (const child of children) {
        if (child.id === targetId) return { chain: [...chain, child], childrenByParent };
        next.push([...chain, child]);
      }
    }
    level = next;
  }
  return null;
}
