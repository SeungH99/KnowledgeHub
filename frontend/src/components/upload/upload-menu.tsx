"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { Menu, type MenuItem } from "@/components/explorer/row-menu";
import { fromFileList } from "./collect";
import { uploadCopy } from "./copy";
import { useUploads } from "./use-uploads";

const ITEMS: MenuItem[] = [
  { id: "file", label: uploadCopy.menu.file, icon: <Icon name="file-text" /> },
  { id: "folder", label: uploadCopy.menu.folder, icon: <Icon name="folder" /> },
];

/**
 * [올리기] 단추와 메뉴 "파일 올리기"·"폴더 올리기"(DR49, 끌어다 놓기의 대안). 고르면 확인 대화상자(DR41)로 간다.
 * 파일 선택 창은 숨은 input이 연다. 메뉴가 닫혀도 input은 남아야 change가 온다.
 */
export function UploadMenu({ variant, onPicked }: { variant: "icon" | "text"; /** 파일을 고른 뒤(서랍을 닫는다). */ onPicked?: () => void }) {
  const uploads = useUploads();
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);

  function picked(event: React.ChangeEvent<HTMLInputElement>) {
    const files = event.target.files;
    if (files && files.length > 0) {
      uploads.begin(fromFileList(files));
      onPicked?.();
    }
    event.target.value = "";
  }

  return (
    <div className="relative">
      {variant === "icon" ? (
        <Button ref={trigger} variant="secondary" size="icon" aria-label={uploadCopy.menu.label} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
          <Icon name="upload" />
        </Button>
      ) : (
        <Button ref={trigger} variant="secondary" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
          <Icon name="upload" />
          {uploadCopy.menu.label}
        </Button>
      )}
      {open ? (
        <Menu
          label={uploadCopy.menu.label}
          items={ITEMS}
          onSelect={(id) => (id === "file" ? fileInput : folderInput).current?.click()}
          onClose={(reason) => {
            setOpen(false);
            if (reason === "escape" || reason === "tab") trigger.current?.focus();
          }}
          className="absolute top-full left-0 mt-1"
          trigger={trigger.current}
        />
      ) : null}
      <input ref={fileInput} type="file" multiple hidden tabIndex={-1} data-testid="upload-file-input" onChange={picked} />
      <input ref={folderInput} type="file" multiple hidden tabIndex={-1} data-testid="upload-folder-input" onChange={picked} {...{ webkitdirectory: "" }} />
    </div>
  );
}
