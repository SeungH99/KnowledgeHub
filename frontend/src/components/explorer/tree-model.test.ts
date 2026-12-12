import { describe, expect, it } from "vitest";
import type { FormatItem } from "@/lib/api/library";
import { copy } from "./copy";
import { checkDocumentName, checkFolderName, creatableFormats, defaultDocumentName, sortFolders, sortRows, type ListRow } from "./tree-model";

const folder = (name: string, id = name) => ({ id, parent_id: "root", name, has_children: false });
const format = (name: string, extensions: string[], edit_grade: FormatItem["edit_grade"] = "SOURCE_TEXT"): FormatItem => ({
  format: name,
  label: name,
  extensions,
  edit_grade,
  icon_key: "file",
});
const FORMATS = [format("md", [".md"]), format("txt", [".txt"]), format("pdf", [".pdf"], "UPLOAD_ONLY"), format("html", [".html", ".htm"])];

describe("sortFolders", () => {
  it("sorts Korean names in natural order (Hangul before Latin) with numbers by value", () => {
    const names = ["제10장", "나 규정", "제2장", "가 규정", "Zeta", "alpha"];
    expect(sortFolders(names.map((name) => folder(name))).map((item) => item.name)).toEqual(["가 규정", "나 규정", "제2장", "제10장", "alpha", "Zeta"]);
  });

  it("does not change the array it was given", () => {
    const input = [folder("나"), folder("가")];
    sortFolders(input);
    expect(input.map((item) => item.name)).toEqual(["나", "가"]);
  });
});

describe("sortRows (DR54: folders first, then documents)", () => {
  const rows: ListRow[] = [
    { kind: "document", id: "d2", name: "나.md", updatedAt: "2026-12-02T00:00:00Z" },
    { kind: "folder", id: "f2", name: "나 폴더", updatedAt: null },
    { kind: "document", id: "d1", name: "가.md", updatedAt: "2026-12-09T00:00:00Z" },
    { kind: "folder", id: "f1", name: "가 폴더", updatedAt: null },
  ];

  it("keeps folders on top and sorts each group by name ascending", () => {
    expect(sortRows(rows, { key: "name", direction: "asc" }).map((row) => row.id)).toEqual(["f1", "f2", "d1", "d2"]);
  });

  it("reverses the order inside each group for a descending name sort, folders still on top", () => {
    expect(sortRows(rows, { key: "name", direction: "desc" }).map((row) => row.id)).toEqual(["f2", "f1", "d2", "d1"]);
  });

  it("sorts documents by modified time and keeps folders by name", () => {
    expect(sortRows(rows, { key: "updated", direction: "desc" }).map((row) => row.id)).toEqual(["f1", "f2", "d1", "d2"]);
    expect(sortRows(rows, { key: "updated", direction: "asc" }).map((row) => row.id)).toEqual(["f1", "f2", "d2", "d1"]);
  });

  it("breaks name ties by modified time, newest first", () => {
    const same: ListRow[] = [
      { kind: "document", id: "old", name: "같은.md", updatedAt: "2026-12-01T00:00:00Z" },
      { kind: "document", id: "new", name: "같은.md", updatedAt: "2026-12-05T00:00:00Z" },
    ];
    expect(sortRows(same, { key: "name", direction: "asc" }).map((row) => row.id)).toEqual(["new", "old"]);
  });
});

describe("checkFolderName", () => {
  it("trims the name", () => {
    expect(checkFolderName("  구매 규정 ")).toEqual({ ok: true, value: "구매 규정" });
  });
  it("asks for a name when it is empty or only spaces", () => {
    expect(checkFolderName("   ")).toEqual({ ok: false, message: copy.nameEmpty });
  });
  it("refuses a slash with its own line", () => {
    expect(checkFolderName("가/나")).toEqual({ ok: false, message: copy.nameSlash });
  });
  it("refuses control and format characters with the general line and never strips them silently", () => {
    expect(checkFolderName("가\u0007나")).toEqual({ ok: false, message: copy.nameForbidden });
    expect(checkFolderName("가‮나")).toEqual({ ok: false, message: copy.nameForbidden });
  });
  it("refuses a name over 200 characters", () => {
    expect(checkFolderName("가".repeat(201))).toEqual({ ok: false, message: copy.nameTooLong });
    expect(checkFolderName("가".repeat(200)).ok).toBe(true);
  });
});

describe("creatableFormats and checkDocumentName", () => {
  it("lists only the formats the format table says an editor exists for", () => {
    expect(creatableFormats(FORMATS).map((item) => item.format)).toEqual(["md", "txt", "html"]);
  });

  it("accepts a name whose extension belongs to a creatable format and returns that format", () => {
    expect(checkDocumentName("회의록.MD", FORMATS)).toEqual({ ok: true, value: "회의록.MD", format: "md" });
    expect(checkDocumentName("a.htm", FORMATS)).toEqual({ ok: true, value: "a.htm", format: "html" });
  });

  it("lists the formats from the table when the extension is not creatable, never hard-coded", () => {
    expect(checkDocumentName("구매 승인 절차.pdf", FORMATS)).toEqual({ ok: false, message: copy.documentFormat(".md, .txt, .html, .htm") });
    expect(checkDocumentName("확장자없음", FORMATS)).toEqual({ ok: false, message: copy.documentFormat(".md, .txt, .html, .htm") });
    expect(checkDocumentName("a.md", [format("md", [".md"]), format("csv", [".csv"], "TABLE_VALUES")]).ok).toBe(true);
    expect(checkDocumentName("a.txt", [format("md", [".md"])])).toEqual({ ok: false, message: copy.documentFormat(".md") });
  });

  it("asks for a name when empty and refuses path separators and control characters", () => {
    expect(checkDocumentName("  ", FORMATS)).toEqual({ ok: false, message: copy.nameEmpty });
    expect(checkDocumentName("a/b.md", FORMATS)).toEqual({ ok: false, message: copy.nameSlash });
    expect(checkDocumentName("a\\b.md", FORMATS)).toEqual({ ok: false, message: copy.nameForbidden });
    expect(checkDocumentName("a\u0000.md", FORMATS)).toEqual({ ok: false, message: copy.nameForbidden });
  });

  it("proposes 새 문서 with the first creatable extension and says where the base name ends", () => {
    expect(defaultDocumentName(FORMATS[0])).toEqual({ name: "새 문서.md", baseLength: 4 });
  });
});

describe("copy.deleteRefused.body", () => {
  it("names both counts, or only the one that is not zero", () => {
    expect(copy.deleteRefused.body(2, 3)).toBe("하위 폴더 2개와 문서 3개가 있습니다. 모두 옮기거나 지운 뒤 다시 시도해 주세요.");
    expect(copy.deleteRefused.body(0, 3)).toBe("문서 3개가 있습니다. 모두 옮기거나 지운 뒤 다시 시도해 주세요.");
    expect(copy.deleteRefused.body(1, 0)).toBe("하위 폴더 1개가 있습니다. 모두 옮기거나 지운 뒤 다시 시도해 주세요.");
  });
});
