import { act, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import type { FolderItem } from "@/lib/api/library";
import { clearFolderCache } from "@/lib/api/folder-cache";
import { FolderPickerDialog, useFolderPickerStore } from "./folder-picker";

const ORG = "11111111-1111-4111-8111-111111111111";
const folder = (id: string, name: string, parent: string | null, has = false): FolderItem => ({ id, parent_id: parent, name, has_children: has });
const FOLDERS = [folder("root", "새봄유통", null, true), folder("a", "구매 규정", "root", true), folder("b", "경비", "root"), folder("a1", "승인", "a")];
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
let failRoot = false;
let requests: string[];

beforeEach(() => {
  resetCsrfToken();
  clearFolderCache();
  failRoot = false;
  requests = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      requests.push(url);
      const parent = new URL(url, "http://x").searchParams.get("parent_id");
      if (failRoot && parent === null) return new Response("{}", { status: 500 });
      const results = FOLDERS.filter((item) => item.parent_id === parent);
      return json({ count: results.length, next: null, previous: null, results });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

function Picker(props: { onConfirm?: (id: string) => void; onClose?: () => void; reason?: (id: string) => string | undefined; open?: boolean }) {
  const picker = useFolderPickerStore(ORG, props.open ?? true);
  return (
    <FolderPickerDialog
      open={props.open ?? true}
      title="질문 범위 고르기"
      treeLabel="질문 범위"
      confirmLabel="범위로 정하기"
      cancelLabel="취소"
      store={picker.store}
      ensureChildren={picker.ensureChildren}
      retryChildren={picker.retryChildren}
      retryRoot={picker.retryRoot}
      disabledReason={props.reason}
      onClose={props.onClose ?? (() => undefined)}
      onConfirm={props.onConfirm ?? (() => undefined)}
    />
  );
}

describe("useFolderPickerStore", () => {
  it("reads the root folder and its children only when the picker is open", async () => {
    const { result, rerender } = renderHook(({ active }) => useFolderPickerStore(ORG, active), { initialProps: { active: false } });
    expect(requests).toEqual([]);

    rerender({ active: true });

    await waitFor(() => expect(result.current.store.rootStatus).toBe("ready"));
    expect(result.current.store.rootId).toBe("root");
    await act(async () => undefined);
    expect(requests.some((url) => url.includes("parent_id=root"))).toBe(true);
  });

  it("does not read again when it is opened a second time", async () => {
    const { result, rerender } = renderHook(({ active }) => useFolderPickerStore(ORG, active), { initialProps: { active: true } });
    await waitFor(() => expect(result.current.store.rootStatus).toBe("ready"));
    const count = requests.length;

    rerender({ active: false });
    rerender({ active: true });

    expect(requests.length).toBe(count);
  });
});

describe("FolderPickerDialog (옮기기 대화상자 모양, 세부 확정 3)", () => {
  it("shows the folder tree inside a dialog (not an alertdialog) titled by the caller", async () => {
    render(<Picker />);

    expect(screen.getByRole("dialog", { name: "질문 범위 고르기" })).toBeTruthy();
    expect(await screen.findByRole("treeitem", { name: "구매 규정" })).toBeTruthy();
    expect(screen.getByRole("tree", { name: "질문 범위" })).toBeTruthy();
  });

  it("keeps the confirm button off until a folder is chosen, then reports the chosen folder", async () => {
    const onConfirm = vi.fn();
    render(<Picker onConfirm={onConfirm} />);
    await screen.findByRole("treeitem", { name: "구매 규정" });
    const confirm = screen.getByRole("button", { name: "범위로 정하기" }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);

    await userEvent.click(screen.getByText("경비"));
    await userEvent.click(confirm);

    expect(onConfirm).toHaveBeenCalledWith("b");
  });

  it("opens sub-folders lazily when the chevron is pressed", async () => {
    render(<Picker />);
    const purchasing = await screen.findByRole("treeitem", { name: "구매 규정" });

    await userEvent.click(within(purchasing).getAllByTestId("tree-chevron")[0]);

    expect(await screen.findByRole("treeitem", { name: "승인" })).toBeTruthy();
  });

  it("does not let the user pick a folder the caller disables, and shows the reason", async () => {
    const onConfirm = vi.fn();
    render(<Picker onConfirm={onConfirm} reason={(id) => (id === "b" ? "고를 수 없는 폴더입니다." : undefined)} />);
    await screen.findByRole("treeitem", { name: /경비/ });

    expect(screen.getByText("고를 수 없는 폴더입니다.")).toBeTruthy();
    await userEvent.click(screen.getByText("경비"));
    expect((screen.getByRole("button", { name: "범위로 정하기" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("closes with Escape and with the cancel button", async () => {
    const onClose = vi.fn();
    render(<Picker onClose={onClose} />);
    await screen.findByRole("treeitem", { name: "구매 규정" });

    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: "취소" }));

    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("says the folders could not be loaded and reads again on retry", async () => {
    failRoot = true;
    render(<Picker />);
    expect(await screen.findByText("폴더를 불러오지 못했습니다.")).toBeTruthy();

    failRoot = false;
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));

    expect(await screen.findByRole("treeitem", { name: "구매 규정" })).toBeTruthy();
  });
});
