import { connection } from "next/server";
import { Suspense } from "react";
import { LoginScreen } from "@/components/auth/login-screen";

export const metadata = { title: "로그인 · KnowledgeHub AI" };

// 시연 배포 여부는 서버 환경(KH_DEMO_LOGIN_ENABLED, 백엔드와 같은 값)으로 정한다. 빌드가 아니라 요청 때 읽어 이미지 하나로 두 배포를 낸다.
export default async function LoginPage() {
  await connection();
  const demoEnabled = process.env.KH_DEMO_LOGIN_ENABLED === "1";
  return (
    <Suspense>
      <LoginScreen demoEnabled={demoEnabled} />
    </Suspense>
  );
}
