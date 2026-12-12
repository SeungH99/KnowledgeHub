"use client";

import { ExplorerMain } from "@/components/explorer/explorer-main";

// KH-S04 문서 관리 탐색기. 트리 칸과 위 막대는 OrgShell(ExplorerFrame)이 그리고, 본문(현재 폴더 이름, 목록)이 이 화면이다.
// 메뉴 이름은 ADMIN "문서 관리", MEMBER·DEMO "문서"(DR34)이고 화면 제목(h1)은 현재 폴더 이름이다.
export default function DocumentsPage() {
  return <ExplorerMain />;
}
