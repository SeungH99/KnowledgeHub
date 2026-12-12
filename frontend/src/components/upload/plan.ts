import type { FormatItem } from "@/lib/api/library";
import type { SkipReason } from "@/lib/api/uploads";
import type { PickedFile } from "./collect";

// 확인 대화상자(DR41)가 보일 계획: 올릴 파일, 건너뛸 파일과 이유, 만들 폴더 수. 서버가 같은 규칙으로 다시 판정한다(upload_batch/services.py _classify).
// 서버 상한(파일 수, 전체 크기)은 값이 서버에만 있어(OPEN-23) 여기서 짐작하지 않는다. 넘으면 POST가 413으로 거절한다.

export type FormatLimit = Pick<FormatItem, "format" | "extensions"> & { max_bytes?: number };
/** FILE_EMPTY는 서버가 FILE_UNSUPPORTED_TYPE으로 묶어 주는 빈 파일(0바이트)이다. 화면은 이유를 나눠 보인다. */
export type PlanSkipReason = SkipReason | "FILE_EMPTY";
export type SkippedPlan = { relativePath: string; reason: PlanSkipReason; limitMb?: number };
export type UploadPlan = {
  accepted: PickedFile[];
  skipped: SkippedPlan[];
  /** 올릴 파일이 필요로 하는 폴더 수(맨 위 폴더와 모든 하위 단계). */
  folderCount: number;
  fileCount: number;
  /** 서버에 보낼 items. 건너뛸 파일도 포함해 묶음이 건너뜀 이유를 기억하게 한다. */
  items: { relative_path: string; size: number }[];
  skippedExtensions: string[];
  supportedExtensions: string[];
  /** 트레이 이름: 모든 파일이 같은 맨 위 폴더 안이면 그 폴더 이름, 아니면 대상 폴더 이름. */
  label: string;
};

const MIB = 1024 * 1024;
const extensionOf = (name: string) => {
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot).toLowerCase() : "";
};
const unique = (values: string[]) => [...new Set(values)];

export function planUpload(picked: readonly PickedFile[], formats: readonly FormatLimit[], targetFolderName: string): UploadPlan {
  const accepted: PickedFile[] = [];
  const skipped: SkippedPlan[] = [];
  for (const item of picked) {
    const extension = extensionOf(item.file.name);
    const format = formats.find((candidate) => candidate.extensions.includes(extension));
    if (!format) skipped.push({ relativePath: item.relativePath, reason: "FILE_UNSUPPORTED_TYPE" });
    else if (item.file.size === 0) skipped.push({ relativePath: item.relativePath, reason: "FILE_EMPTY" });
    else if (format.max_bytes !== undefined && item.file.size > format.max_bytes)
      skipped.push({ relativePath: item.relativePath, reason: "FILE_TOO_LARGE", limitMb: Math.round((format.max_bytes / MIB) * 10) / 10 });
    else accepted.push(item);
  }

  const folders = new Set<string>();
  for (const item of accepted) {
    const parts = item.relativePath.split("/").slice(0, -1);
    for (let depth = 1; depth <= parts.length; depth += 1) folders.add(parts.slice(0, depth).join("/"));
  }
  const tops = unique(picked.map((item) => item.relativePath.split("/")[0]));
  const allNested = picked.length > 0 && picked.every((item) => item.relativePath.includes("/"));

  return {
    accepted,
    skipped,
    folderCount: folders.size,
    fileCount: accepted.length,
    items: picked.map((item) => ({ relative_path: item.relativePath, size: item.file.size })),
    // 확장자는 경로가 아니라 파일 이름에서 읽는다(점이 든 폴더 이름 "자료.v2/readme"를 확장자로 보지 않는다).
    skippedExtensions: unique(skipped.filter((item) => item.reason === "FILE_UNSUPPORTED_TYPE").map((item) => extensionOf(item.relativePath.split("/").at(-1) ?? "")).filter(Boolean)),
    supportedExtensions: formats.flatMap((format) => format.extensions),
    label: allNested && tops.length === 1 ? tops[0] : targetFolderName,
  };
}
