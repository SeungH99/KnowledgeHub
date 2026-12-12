import type { FolderItem } from "@/lib/api/library";
import { copy } from "./copy";
import type { MenuItem } from "./row-menu";
import { useExplorer } from "./use-explorer";

/**
 * 폴더 행 메뉴의 항목과 동작(DR48, 세부 확정 11). 트리와 목록이 같은 규칙을 쓴다.
 * MEMBER·DEMO: 열기, 이 폴더에 질문. ADMIN: 이름 바꾸기, 옮기기, 지우기는 역할 범위 안에서만, 루트는 셋 다 없다.
 */
export function useFolderMenu() {
  const explorer = useExplorer();

  function items(folder: FolderItem | undefined): MenuItem[] {
    if (!folder) return [];
    const list: MenuItem[] = [];
    if (!explorer.isAdmin) list.push({ id: "open", label: copy.menu.open });
    if (explorer.canRename(folder)) list.push({ id: "rename", label: copy.menu.rename });
    if (explorer.canMoveOrDelete(folder)) list.push({ id: "move", label: copy.menu.move });
    list.push({ id: "ask", label: copy.menu.ask });
    // 지우기는 메뉴 맨 아래 danger-text(SB-KH-S04-1440 ⑫, DR48).
    if (explorer.canMoveOrDelete(folder)) list.push({ id: "remove", label: copy.menu.remove, danger: true });
    return list;
  }

  function run(folderId: string, itemId: string, area: "tree" | "list") {
    if (itemId === "open") explorer.openFolder(folderId);
    else if (itemId === "ask") explorer.askIn(folderId);
    else if (itemId === "rename") explorer.startRename(folderId, area);
    else if (itemId === "move") explorer.openDialog({ kind: "move", folderId, failure: null });
    else if (itemId === "remove") explorer.openDialog({ kind: "delete", folderId, failure: null });
  }

  return { items, run };
}
