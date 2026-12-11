import type { Role } from "@/lib/api/auth";
import { accessCheckPath, askPath, documentsPath } from "@/lib/routes";
import type { IconName } from "@/components/ui/icon";

export type NavItem = { id: "ask" | "documents" | "access-check"; label: string; icon: IconName; href: (orgId: string) => string };

const ASK: NavItem = { id: "ask", label: "질의", icon: "message-square", href: askPath };
const DOCUMENTS_ADMIN: NavItem = { id: "documents", label: "문서 관리", icon: "files", href: documentsPath };
const DOCUMENTS_READER: NavItem = { ...DOCUMENTS_ADMIN, label: "문서" };
const ACCESS_CHECK: NavItem = { id: "access-check", label: "접근 판정 확인", icon: "shield-check", href: accessCheckPath };

/** 메뉴(화면정의서 DR1, DR34): "문서"는 모든 역할이 같은 탐색기를 열고 이름만 다르다. 접근 판정 확인은 ADMIN에게만 보인다. */
export function navItemsFor(role: Role): NavItem[] {
  return role === "ADMIN" ? [ASK, DOCUMENTS_ADMIN, ACCESS_CHECK] : [ASK, DOCUMENTS_READER];
}

export function isCurrent(item: NavItem, pathname: string, orgId: string): boolean {
  const base = item.href(orgId);
  return pathname === base || pathname.startsWith(`${base}/`);
}
