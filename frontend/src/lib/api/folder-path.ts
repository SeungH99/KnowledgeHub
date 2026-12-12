import { cachedChain } from "./folder-cache";
import { fetchFolders, type FolderItem } from "./library";

// 폴더 하나의 부모 사슬을 읽는 API가 없다(이슈 13 "구현 반영"). 그래서 루트에서 한 단계씩 내려가며 찾는다(너비 우선).
// 새로고침 뒤 문서 상세의 "← 문서 목록"이 그 폴더를 열고, 상세가 폴더 위치("구매 규정 / 승인")를 보이는 데 쓴다.

const MAX_READS = 200;

export type FolderChain = { chain: FolderItem[]; childrenByParent: Map<string, FolderItem[]> };

export async function findFolderChain(orgId: string, targetId: string, signal?: AbortSignal): Promise<FolderChain | null> {
  // 탐색기가 방금 읽은 폴더로 사슬이 이어지면 요청 없이 답한다. 없을 때만 아래에서 루트부터 찾는다.
  const known = cachedChain(orgId, targetId);
  if (known) return { chain: known, childrenByParent: new Map() };
  const [root] = await fetchFolders(orgId, null, signal);
  if (!root) return null;
  const childrenByParent = new Map<string, FolderItem[]>();
  if (root.id === targetId) return { chain: [root], childrenByParent };
  let level: FolderItem[][] = [[root]];
  let reads = 1; // 루트를 읽은 것도 센다
  while (level.length > 0) {
    const next: FolderItem[][] = [];
    for (const chain of level) {
      const tail = chain[chain.length - 1];
      if (!tail.has_children) continue;
      // 넓은 단계 하나가 상한을 넘지 않도록 읽기 직전마다 센다.
      if (reads >= MAX_READS) return null;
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
