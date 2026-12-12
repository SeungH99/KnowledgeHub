import { describe, expect, it } from "vitest";
import type { FormatItem } from "@/lib/api/library";
import { planUpload } from "./plan";

const MIB = 1024 * 1024;
const FORMATS: (FormatItem & { max_bytes: number })[] = [
  { format: "pdf", label: "PDF", extensions: [".pdf"], edit_grade: "UPLOAD_ONLY", icon_key: "file-text", max_bytes: 25 * MIB },
  { format: "md", label: "마크다운", extensions: [".md"], edit_grade: "SOURCE_TEXT", icon_key: "file-pen-line", max_bytes: 2 * MIB },
  { format: "txt", label: "텍스트", extensions: [".txt"], edit_grade: "SOURCE_TEXT", icon_key: "file", max_bytes: 2 * MIB },
];
function pick(relativePath: string, size = 10) {
  const file = new File([], relativePath.split("/").at(-1)!);
  Object.defineProperty(file, "size", { value: size });
  return { relativePath, file };
}

describe("planUpload", () => {
  it("counts the folders the accepted files need (every level) and the files to upload", () => {
    const plan = planUpload([pick("자료/a.pdf"), pick("자료/승인/b.md"), pick("자료/양식/c.txt")], FORMATS, "구매 규정");
    expect(plan.fileCount).toBe(3);
    expect(plan.folderCount).toBe(3);
    expect(plan.label).toBe("자료");
  });

  it("skips unknown extensions as unsupported, empty files for their own reason, and too-large files with the limit of their format", () => {
    const plan = planUpload([pick("a.hwp"), pick("b.pdf", 0), pick("c.pdf", 26 * MIB), pick("d.md", 3 * MIB), pick("e.pdf")], FORMATS, "구매 규정");
    expect(plan.skipped.map((item) => [item.relativePath, item.reason])).toEqual([
      ["a.hwp", "FILE_UNSUPPORTED_TYPE"],
      ["b.pdf", "FILE_EMPTY"],
      ["c.pdf", "FILE_TOO_LARGE"],
      ["d.md", "FILE_TOO_LARGE"],
    ]);
    expect(plan.skipped.find((item) => item.relativePath === "c.pdf")?.limitMb).toBe(25);
    expect(plan.skipped.find((item) => item.relativePath === "d.md")?.limitMb).toBe(2);
    expect(plan.accepted.map((item) => item.relativePath)).toEqual(["e.pdf"]);
  });

  it("lists the extensions that were skipped and the deployed extensions for the reason line", () => {
    const plan = planUpload([pick("a.hwp"), pick("b.zip"), pick("c.hwp")], FORMATS, "구매 규정");
    expect(plan.skippedExtensions).toEqual([".hwp", ".zip"]);
    expect(plan.supportedExtensions).toEqual([".pdf", ".md", ".txt"]);
  });

  it("sends every picked file to the server, skipped ones included, so the batch keeps the skip reasons", () => {
    const plan = planUpload([pick("a.hwp", 7), pick("b.pdf", 9)], FORMATS, "구매 규정");
    expect(plan.items).toEqual([
      { relative_path: "a.hwp", size: 7 },
      { relative_path: "b.pdf", size: 9 },
    ]);
  });

  it("labels the batch with the target folder when the files do not share one top folder", () => {
    expect(planUpload([pick("a.pdf"), pick("b.md")], FORMATS, "구매 규정").label).toBe("구매 규정");
    expect(planUpload([pick("x/a.pdf"), pick("y/b.md")], FORMATS, "구매 규정").label).toBe("구매 규정");
  });

  it("matches extensions without regard to case", () => {
    expect(planUpload([pick("A.PDF")], FORMATS, "구매 규정").accepted).toHaveLength(1);
  });

  it("takes the skipped extension from the file name, not from a dotted folder name in the path", () => {
    const plan = planUpload([pick("자료.v2/readme"), pick("자료.v2/a.hwp")], FORMATS, "구매 규정");
    expect(plan.skippedExtensions).toEqual([".hwp"]);
    expect(plan.skipped).toHaveLength(2);
  });

  it("does not list the extension of an empty file among the unsupported extensions", () => {
    const plan = planUpload([pick("a.pdf", 0), pick("b.hwp")], FORMATS, "구매 규정");
    expect(plan.skippedExtensions).toEqual([".hwp"]);
  });
});
