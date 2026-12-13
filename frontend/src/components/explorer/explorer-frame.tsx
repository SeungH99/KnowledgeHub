"use client";

import { useEffect, useState, type ComponentProps, type ReactNode } from "react";
import { AppShell } from "@/components/app-shell/app-shell";
import { Overlay } from "@/components/app-shell/overlay";
import { UploadDialog } from "@/components/upload/upload-dialog";
import { UploadProvider } from "@/components/upload/use-uploads";
import { useMediaQuery } from "@/hooks/use-media-query";
import { copy } from "./copy";
import { DeleteDialog, MoveDialog, RefusalDialog } from "./explorer-dialogs";
import { CollapsedTree, ExplorerPanel } from "./explorer-panel";
import { useExplorer } from "./use-explorer";

type FrameProps = Omit<ComponentProps<typeof AppShell>, "variant" | "treeSlot" | "treeCollapsed" | "topbarTitle" | "topbarBack" | "menuExtra" | "onMenuDrawerChange"> & {
  children: ReactNode;
  /** 편집기(KH-S09)의 틀: 1280px 이상에서도 트리를 56px로 접어 시작한다(DR31). */
  editor?: boolean;
};

/**
 * 문서 관리 화면의 틀(DR31, DR47, 세부 확정 15, 16). 앱 셸의 레일 옆 트리 칸을 폭에 맞게 채운다.
 * 1280px 이상: 트리 280(접으면 56). 768~1279: 접힌 56 폴더 단추, 누르면 덮는 서랍. 768 미만: 위 막대(메뉴, 뒤로, 현재 폴더)와 메뉴 서랍 안 트리.
 */
export function ExplorerFrame({ children, editor = false, ...shell }: FrameProps) {
  const explorer = useExplorer();
  const hasRail = useMediaQuery("(min-width: 768px)");
  const wide = useMediaQuery("(min-width: 1280px)");
  const [collapsed, setCollapsed] = useState(editor);
  // 목록과 편집기는 같은 틀을 이어 쓰므로(주소만 바뀐다) 편집기로 들어가면 접고 목록으로 돌아오면 펼친다.
  useEffect(() => setCollapsed(editor), [editor]);
  const [drawer, setDrawer] = useState(false);
  // 서랍 안 트리는 처음 열 때 그린다(닫힌 서랍은 퇴장 애니메이션을 위해 남겨 두지만 트리가 둘 있을 이유는 없다).
  const [drawerUsed, setDrawerUsed] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  // 서랍을 연 채 1280px 이상으로 넓히면 서랍을 닫고 펼친 트리를 보인다(세부 확정 15).
  useEffect(() => {
    if (wide) setDrawer(false);
  }, [wide]);

  // 트리가 화면에 보이는가: 1280 이상은 접지 않았을 때, 768~1279는 서랍이 열렸을 때, 768 미만은 메뉴 서랍이 열렸을 때.
  const { setTreeVisible } = explorer;
  const treeOnScreen = hasRail ? (wide ? !collapsed : drawer) : menuOpen;
  useEffect(() => setTreeVisible(treeOnScreen), [treeOnScreen, setTreeVisible]);

  const parentId = explorer.parentId;
  const slot = hasRail ? (
    wide && !collapsed ? (
      <ExplorerPanel onCollapse={() => setCollapsed(true)} />
    ) : (
      <>
        <CollapsedTree
          expandLabel={wide ? copy.expandTree : copy.openTree}
          onOpen={() => {
            if (wide) setCollapsed(false);
            else {
              setDrawerUsed(true);
              setDrawer(true);
            }
          }}
        />
        {!wide ? (
          <Overlay
            open={drawer}
            onClose={() => setDrawer(false)}
            side="left"
            label={copy.treeLabel}
            // 서랍은 레일 옆(x = 레일 폭)에서 시작하고 막은 목록 쪽만 덮는다. 레일은 눌러 쓸 수 있다(SB 3, 4).
            className="left-rail-width"
            panelClassName="w-tree-width"
            getInertTargets={() => Array.from(document.querySelectorAll("[data-shell=main],[data-shell=topbar]"))}
          >
            {drawerUsed ? <ExplorerPanel onChoose={() => setDrawer(false)} onDraft={() => setDrawer(false)} onClose={() => setDrawer(false)} /> : null}
          </Overlay>
        ) : null}
      </>
    )
  ) : null;

  return (
    <UploadProvider>
      <AppShell
        {...shell}
        variant="explorer"
        treeSlot={slot}
        treeCollapsed={wide && collapsed}
        topbarTitle={explorer.current?.name}
        topbarBack={{
          label: parentId ? copy.backToParent : copy.noParentLabel,
          disabled: !parentId,
          onClick: () => parentId && explorer.openFolder(parentId),
        }}
        onMenuDrawerChange={setMenuOpen}
        menuExtra={(close) => (hasRail ? null : <ExplorerPanel onChoose={close} onDraft={close} compactTray />)}
      >
        {children}
      </AppShell>
      <DeleteDialog />
      <RefusalDialog />
      <MoveDialog />
      <UploadDialog />
    </UploadProvider>
  );
}
