"use client";

import { AccessCheckScreen } from "@/components/access-check/access-check-screen";

// KH-S07 접근 판정 확인. 관리자가 아니면 화면정의서 공통 상태의 중립 안내를 보인다(역할 제한, 시연 차단).
export default function AccessCheckPage() {
  return <AccessCheckScreen />;
}
