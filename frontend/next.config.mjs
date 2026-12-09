// 같은 오리진으로 /api/v1/ 요청을 백엔드(kh-backend)에 넘긴다(시스템 아키텍처 1절: 브라우저는 같은 오리진 세션을 쓴다).
// 빌드 때 굳는 값이다. Docker 이미지는 BACKEND_INTERNAL_URL 빌드 인자로 정한다.
const backend = process.env.BACKEND_INTERNAL_URL ?? "http://127.0.0.1:8300";

/** @type {import('next').NextConfig} */
const nextConfig = {
  poweredByHeader: false,
  // Django URL은 끝 슬래시가 있다. Next가 슬래시를 떼어 리다이렉트하지 않게 하고 슬래시 있는 경로를 따로 넘긴다.
  skipTrailingSlashRedirect: true,
  async rewrites() {
    return [
      { source: "/api/v1/:path*/", destination: `${backend}/api/v1/:path*/` },
      { source: "/api/v1/:path*", destination: `${backend}/api/v1/:path*` },
    ];
  },
};

export default nextConfig;
