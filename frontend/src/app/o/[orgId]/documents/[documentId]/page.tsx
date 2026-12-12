"use client";

import { useParams } from "next/navigation";
import { DocumentDetailScreen } from "@/components/document/document-detail";

// KH-S05 문서 상세와 작업 상태. 앱 셸은 질의 화면과 같은 사이드바 배치다(탐색기 틀은 /documents 목록에만).
export default function DocumentDetailPage() {
  const { documentId } = useParams<{ documentId: string }>();
  return <DocumentDetailScreen documentId={documentId} />;
}
