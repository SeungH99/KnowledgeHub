// pdf.js 자원(워커, CMap, 표준 글꼴, wasm, ICC)을 node_modules에서 public/pdfjs로 복사한다. 자체 호스팅이라 CDN을 쓰지 않는다(화면정의서 DR22).
// public/pdfjs는 생성물이라 저장소에 넣지 않는다(.gitignore). `npm run dev`와 `npm run build` 앞에서 자동으로 돈다.
import { cpSync, existsSync, mkdirSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const source = join(root, "node_modules", "pdfjs-dist");
const target = join(root, "public", "pdfjs");

if (!existsSync(source)) {
  console.error("pdfjs-dist가 설치되어 있지 않습니다. npm ci를 먼저 실행하세요.");
  process.exit(1);
}
rmSync(target, { recursive: true, force: true });
mkdirSync(target, { recursive: true });
cpSync(join(source, "build", "pdf.worker.min.mjs"), join(target, "pdf.worker.min.mjs"));
for (const directory of ["cmaps", "standard_fonts", "wasm", "iccs"]) cpSync(join(source, directory), join(target, directory), { recursive: true });
cpSync(join(source, "LICENSE"), join(target, "LICENSE"));
console.log("pdf.js 자원을 public/pdfjs로 복사했습니다.");
