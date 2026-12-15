import { defineConfig, mergeConfig } from "vitest/config";
import base from "./vitest.config";

// 기본 설정에 지연 setup과 그 순서를 확인하는 시험(*.stall.tsx)만 더한다. 기본 설정은 복사하지 않는다.
export default mergeConfig(
  base,
  defineConfig({
    test: {
      include: ["src/**/*.stall.{ts,tsx}"],
      setupFiles: ["./vitest.stall.setup.ts"],
    },
  }),
);
