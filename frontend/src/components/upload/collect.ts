// 끌어다 놓은 것과 고른 파일에서 (파일, 상대 경로)를 모은다(API 명세서 3절 items[].relative_path, DR49).
// 폴더는 File and Directory Entries API(webkitGetAsEntry)로 끝까지 읽는다. 빈 폴더는 파일이 없어 만들 수 없다(묶음 API는 파일 목록만 받는다).

export type PickedFile = { file: File; relativePath: string };

// 운영체제가 폴더에 몰래 넣는 관리 파일. 사용자가 고른 것이 아니라서 건너뜀 목록에 올리지 않고 조용히 뺀다.
const SYSTEM_FILES = new Set([".ds_store", "thumbs.db", "desktop.ini"]);
const isSystemFile = (name: string) => SYSTEM_FILES.has(name.toLowerCase());

/** 파일 선택 창 결과. 폴더 선택(webkitdirectory)이면 webkitRelativePath가 "폴더/하위/파일" 꼴이다. */
export function fromFileList(files: ArrayLike<File>): PickedFile[] {
  return Array.from(files)
    .filter((file) => !isSystemFile(file.name))
    .map((file) => ({ file, relativePath: file.webkitRelativePath || file.name }));
}

const entryFile = (entry: FileSystemFileEntry) => new Promise<File>((resolve, reject) => entry.file(resolve, reject));

/** readEntries는 한 번에 일부(브라우저는 최대 100개)만 주므로 빈 배열이 올 때까지 이어 읽는다. */
async function readAllEntries(reader: FileSystemDirectoryReader): Promise<FileSystemEntry[]> {
  const entries: FileSystemEntry[] = [];
  for (;;) {
    const batch = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject));
    if (batch.length === 0) return entries;
    entries.push(...batch);
  }
}

async function walk(entry: FileSystemEntry, out: PickedFile[]): Promise<void> {
  if (entry.isFile) {
    if (isSystemFile(entry.name)) return;
    out.push({ file: await entryFile(entry as FileSystemFileEntry), relativePath: entry.fullPath.replace(/^\/+/, "") });
    return;
  }
  if (entry.isDirectory) {
    for (const child of await readAllEntries((entry as FileSystemDirectoryEntry).createReader())) await walk(child, out);
  }
}

/** 끌어다 놓은 데이터. 항목의 entry API가 없으면(옛 브라우저) 평평한 files로 대신한다. */
export async function fromDataTransfer(transfer: DataTransfer): Promise<PickedFile[]> {
  // items는 이벤트가 끝나면 비워지므로 entry를 먼저 모두 꺼낸다.
  const entries = Array.from(transfer.items ?? [])
    .filter((item) => item.kind === "file")
    .map((item) => item.webkitGetAsEntry?.() ?? null)
    .filter((entry): entry is FileSystemEntry => entry !== null);
  if (entries.length === 0) return fromFileList(Array.from(transfer.files ?? []));
  const out: PickedFile[] = [];
  for (const entry of entries) await walk(entry, out);
  return out;
}
