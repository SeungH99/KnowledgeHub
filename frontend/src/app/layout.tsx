import type { Metadata } from "next";
import { Lexend, Noto_Sans_KR } from "next/font/google";
import type { ReactNode } from "react";
import { Providers } from "./providers";
import "./globals.css";

// 제목·라벨의 라틴 글자는 Lexend, 한글과 본문은 Noto Sans KR(SIL OFL 1.1). 빌드 때 받아 자체 호스팅한다(방문자 브라우저가 Google에 요청하지 않는다).
// 한글 조각은 unicode-range로 필요할 때만 불러온다.
const lexend = Lexend({ subsets: ["latin"], variable: "--font-lexend", display: "swap" });
const notoSansKr = Noto_Sans_KR({ subsets: ["latin"], variable: "--font-noto-sans-kr", display: "swap" });

export const metadata: Metadata = {
  title: "KnowledgeHub AI",
  description: "사내 가상 문서를 한국어로 질의하고 근거 위치를 확인합니다.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko" className={`${lexend.variable} ${notoSansKr.variable}`}>
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
