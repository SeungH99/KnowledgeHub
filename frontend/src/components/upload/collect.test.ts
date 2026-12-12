import { describe, expect, it } from "vitest";
import { fromDataTransfer, fromFileList } from "./collect";

function file(name: string, content = "x") {
  return new File([content], name);
}

type FakeEntry = FakeFile | FakeDir;
type FakeFile = { isFile: true; isDirectory: false; name: string; fullPath: string; file: (done: (file: File) => void, fail: (error: unknown) => void) => void };
type FakeDir = {
  isFile: false;
  isDirectory: true;
  name: string;
  fullPath: string;
  createReader: () => { readEntries: (done: (entries: FakeEntry[]) => void, fail: (error: unknown) => void) => void };
};

const fileEntry = (path: string, content = "x"): FakeFile => ({
  isFile: true,
  isDirectory: false,
  name: path.split("/").at(-1)!,
  fullPath: `/${path}`,
  file: (done) => done(file(path.split("/").at(-1)!, content)),
});

/** 브라우저처럼 readEntries를 한 번에 pageSize개씩만 돌려주고 빈 배열로 끝낸다. */
const dirEntry = (path: string, children: FakeEntry[], pageSize = 2): FakeDir => ({
  isFile: false,
  isDirectory: true,
  name: path.split("/").at(-1)!,
  fullPath: `/${path}`,
  createReader: () => {
    let cursor = 0;
    return {
      readEntries: (done) => {
        const page = children.slice(cursor, cursor + pageSize);
        cursor += pageSize;
        done(page);
      },
    };
  },
});

const transfer = (entries: FakeEntry[], files: File[] = []) =>
  ({
    items: entries.map((entry) => ({ kind: "file", webkitGetAsEntry: () => entry, getAsFile: () => null })),
    files,
  }) as unknown as DataTransfer;

describe("fromFileList", () => {
  it("keeps the folder-relative path the folder picker reports and falls back to the bare name for single files", () => {
    const nested = file("b.pdf");
    Object.defineProperty(nested, "webkitRelativePath", { value: "자료/승인/b.pdf" });
    const picked = fromFileList([nested, file("c.md")]);
    expect(picked.map((item) => item.relativePath)).toEqual(["자료/승인/b.pdf", "c.md"]);
  });
});

describe("fromDataTransfer", () => {
  it("reads a dropped folder recursively, past the 100-entry paging of readEntries, and keeps the relative paths", async () => {
    const root = dirEntry("자료", [fileEntry("자료/a.pdf"), fileEntry("자료/b.md"), dirEntry("자료/승인", [fileEntry("자료/승인/c.txt"), fileEntry("자료/승인/d.pdf"), fileEntry("자료/승인/e.md")])]);

    const picked = await fromDataTransfer(transfer([root]));

    expect(picked.map((item) => item.relativePath).sort()).toEqual(["자료/a.pdf", "자료/b.md", "자료/승인/c.txt", "자료/승인/d.pdf", "자료/승인/e.md"]);
    expect(picked.every((item) => item.file instanceof File)).toBe(true);
  });

  it("takes dropped single files as bare names", async () => {
    const picked = await fromDataTransfer(transfer([fileEntry("a.pdf"), fileEntry("b.md")]));
    expect(picked.map((item) => item.relativePath)).toEqual(["a.pdf", "b.md"]);
  });

  it("falls back to the plain file list when the browser has no entry API", async () => {
    const plain = { items: [], files: [file("a.pdf")] } as unknown as DataTransfer;
    const picked = await fromDataTransfer(plain);
    expect(picked.map((item) => item.relativePath)).toEqual(["a.pdf"]);
  });

  it("drops the operating system's own bookkeeping files without listing them", async () => {
    const root = dirEntry("자료", [fileEntry("자료/.DS_Store"), fileEntry("자료/Thumbs.db"), fileEntry("자료/a.pdf")]);
    const picked = await fromDataTransfer(transfer([root]));
    expect(picked.map((item) => item.relativePath)).toEqual(["자료/a.pdf"]);
  });
});
