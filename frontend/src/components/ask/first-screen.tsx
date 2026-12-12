"use client";

import Link from "next/link";
import type { FolderItem } from "@/lib/api/library";
import type { SeedQuestion } from "@/lib/api/queries";
import { documentsPath } from "@/lib/routes";
import { buttonVariants, Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useFocusOnMount } from "@/hooks/use-focus-on-mount";
import { askCopy } from "./copy";

const SEED_LIMIT = 4;

type Props = {
  orgId: string;
  isAdmin: boolean;
  /** null이면 아직 읽는 중이거나 읽지 못했다. */
  seeds: readonly SeedQuestion[] | null;
  seedsFailed: boolean;
  /** 볼 수 있는 최상위 폴더(서버가 폴더 가시성 함수로 허용분만 준다). null이면 읽는 중. */
  folders: readonly FolderItem[] | null;
  /** 볼 수 있는 문서가 0개(DR35). */
  noDocuments: boolean;
  /** 예시 질문을 누르면 그 질문을 입력창에 넣는다. 바로 보내지 않는다. */
  onSeed: (seed: SeedQuestion) => void;
  /** 폴더 칩을 누르면 범위 칩만 채운다. 보내지 않는다(세부 확정 2). */
  onFolder: (folder: FolderItem) => void;
  focus?: boolean;
};

/** 대화가 없을 때의 가운데 영역(DR7, DR35): 한 줄 소개, 예시 질문 3~4개, 볼 수 있는 폴더 칩. */
export function FirstScreen({ orgId, isAdmin, seeds, seedsFailed, folders, noDocuments, onSeed, onFolder, focus = true }: Props) {
  const heading = useFocusOnMount<HTMLHeadingElement>(focus);
  return (
    <div className="flex flex-col gap-space-lg">
      <h1 ref={heading} tabIndex={-1} className="m-0 font-head text-display text-text outline-none">
        {askCopy.intro}
      </h1>
      {noDocuments ? (
        <div className="flex flex-col items-start gap-space-md">
          <p className="m-0 text-text-secondary">{askCopy.noDocuments}</p>
          {isAdmin ? (
            <Link href={documentsPath(orgId)} className={buttonVariants({ variant: "secondary" })}>
              <Icon name="files" />
              {askCopy.manageDocuments}
            </Link>
          ) : null}
        </div>
      ) : (
        <>
          {seeds && seeds.length > 0 ? (
            <div role="group" aria-label={askCopy.seedLabel} className="flex flex-col gap-space-sm">
              <p aria-hidden="true" className="m-0 text-label text-text-muted">
                {askCopy.seedLabel}
              </p>
              <div className="flex flex-wrap items-start gap-space-sm">
                {seeds.slice(0, SEED_LIMIT).map((seed) => (
                  <Button key={seed.id} variant="secondary" onClick={() => onSeed(seed)} className="h-auto min-h-touch-target whitespace-normal py-2 text-left">
                    {seed.text}
                  </Button>
                ))}
              </div>
            </div>
          ) : null}
          {seedsFailed ? <p className="m-0 text-caption text-text-secondary">{askCopy.firstScreenFailed}</p> : null}
          {folders && folders.length > 0 ? (
            <div role="group" aria-label={askCopy.folderChipsLabel} className="flex flex-col gap-space-sm">
              <p aria-hidden="true" className="m-0 text-label text-text-muted">
                {askCopy.folderChipsLabel}
              </p>
              <div className="flex flex-wrap gap-space-sm">
                {folders.map((folder) => (
                  <Button key={folder.id} variant="secondary" onClick={() => onFolder(folder)} className="h-auto min-h-touch-target whitespace-normal py-2 text-left">
                    <Icon name="folder" />
                    {folder.name}
                  </Button>
                ))}
              </div>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
