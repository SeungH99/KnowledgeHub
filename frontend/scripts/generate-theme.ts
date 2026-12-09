// `npm run theme`: src/design/tokens.json -> src/app/tokens.css
import { readFileSync, writeFileSync } from "node:fs";
import { buildThemeCss } from "../src/design/theme.ts";

const tokens = JSON.parse(readFileSync(new URL("../src/design/tokens.json", import.meta.url), "utf8"));
writeFileSync(new URL("../src/app/tokens.css", import.meta.url), buildThemeCss(tokens));
console.log("src/app/tokens.css 생성 완료");
