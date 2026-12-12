"use client";

import { useParams } from "next/navigation";
import { ViewerScreen } from "@/components/viewer/viewer-screen";

// KH-S10 열람 전용 문서 화면. 모든 역할이 쓴다(ADMIN의 관리 화면 KH-S05는 /documents/{id}로 따로 있다). 앱 셸은 질의 화면과 같은 사이드바 배치다.
export default function ViewPage() {
  const { documentId } = useParams<{ documentId: string }>();
  return <ViewerScreen documentId={documentId} />;
}
