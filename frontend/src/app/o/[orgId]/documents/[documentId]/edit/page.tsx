"use client";

import { useParams } from "next/navigation";
import { EditorScreen } from "@/components/editor/editor-screen";

// KH-S09 문서 편집기(원문 평문, ADMIN 전용). 앱 셸은 문서 관리 화면과 같은 레일 + 접힌 트리 배치다(DR31).
export default function DocumentEditPage() {
  const { documentId } = useParams<{ documentId: string }>();
  return <EditorScreen documentId={documentId} />;
}
