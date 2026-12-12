"use client";

import { AskScreen } from "@/components/ask/ask-screen";

// KH-S03 질의 화면. 상태는 /o/{orgId}/ 화면 틀의 AskProvider가 갖고, /ask 와 /ask/{conversationId} 두 주소가 같은 화면을 그린다.
export default function AskPage() {
  return <AskScreen />;
}
