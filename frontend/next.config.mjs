// 같은 오리진으로 /api/v1/ 요청을 백엔드(kh-backend)에 넘긴다(시스템 아키텍처 1절: 브라우저는 같은 오리진 세션을 쓴다).
// 빌드 때 굳는 값이다. Docker 이미지는 BACKEND_INTERNAL_URL 빌드 인자로 정한다.
const backend = process.env.BACKEND_INTERNAL_URL ?? "http://127.0.0.1:8300";

/** @type {import('next').NextConfig} */
const nextConfig = {
  poweredByHeader: false,
  // Next가 응답을 gzip하면 rewrites로 넘기는 질의 SSE(POST /queries/)가 끝날 때까지 쌓여 단계 알림이 결과와 한꺼번에 온다(이슈 15에서 확인).
  // 압축은 앞단(Nginx)이 맡고 그쪽도 이 경로만 버퍼링을 끄고 압축에서 뺀다(API 명세서 4절, Outside #11).
  compress: false,
  // Django URL은 끝 슬래시가 있다. Next가 슬래시를 떼어 리다이렉트하지 않게 하고 슬래시 있는 경로를 따로 넘긴다.
  skipTrailingSlashRedirect: true,
  // rewrites가 넘기는 요청 본문은 기본 10MB까지만 읽는다(넘으면 뒤가 잘려 올리기가 끝나지 않는다). 가장 큰 형식 상한이 25 MiB(PDF, PPTX, CSV)이므로 multipart 여유를 더해 30mb로 올린다.
  experimental: { proxyClientMaxBodySize: "30mb" },
  // 화면 응답(페이지와 정적 파일)의 보안 헤더. /api/v1과 /api/v1/ 아래는 rewrites로 Django에 넘어가고 Django가 같은 헤더를 이미 붙이므로 뺀다(두 번 붙지 않게). /api/v10처럼 이름만 비슷한 경로는 화면 경로다.
  // KH 화면의 iframe은 srcdoc뿐이라(html-viewer, preview-frame) X-Frame-Options: DENY의 영향을 받지 않는다.
  // Strict-Transport-Security는 화면 응답에서 앞단(게이트웨이)이 붙이고, Content-Security-Policy는 아직 없다.
  async headers() {
    return [
      {
        source: "/((?!api/v1(?:/|$)).*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "same-origin" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
    ];
  },
  async rewrites() {
    return [
      { source: "/api/v1/:path*/", destination: `${backend}/api/v1/:path*/` },
      { source: "/api/v1/:path*", destination: `${backend}/api/v1/:path*` },
    ];
  },
};

export default nextConfig;
