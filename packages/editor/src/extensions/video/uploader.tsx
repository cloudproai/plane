/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Button } from "@makeplane/propel/components/button";
import { VideoOutline } from "@makeplane/propel/icons";
import { useEditorState } from "@tiptap/react";
import { useCallback, useEffect, useRef, useState } from "react";
// plane imports
import { cn } from "@plane/utils";
// constants
import { ACCEPTED_VIDEO_MIME_TYPES } from "@/constants/config";
import { ADDITIONAL_EXTENSIONS } from "@/constants/extensions";
// helpers
import { EFileError } from "@/helpers/file";
// hooks
import { uploadFirstFileAndInsertRemaining, useDropZone, useUploader } from "@/hooks/use-file-upload";
// local imports
import type { TVideoNodeViewProps } from "./node-view";

export function VideoUploader(props: TVideoNodeViewProps) {
  const { editor, extension, getPos, node, selected, updateAttributes } = props;
  const { id } = node.attrs;
  const { fileHandler } = extension.options;
  const { maxVideoFileSize } = fileHandler.validation;
  // states
  const [hasFailed, setHasFailed] = useState(false);
  // refs
  const inputRef = useRef<HTMLInputElement>(null);
  // in percent
  const progress = useEditorState({
    editor,
    selector: ({ editor: currentEditor }) => currentEditor.storage.utility?.assetsUploadStatus?.[id ?? ""],
  });

  const { isUploading, uploadFile } = useUploader({
    acceptedMimeTypes: ACCEPTED_VIDEO_MIME_TYPES,
    editorCommand: useCallback(
      async (file: File) => {
        setHasFailed(false);
        try {
          return await fileHandler.upload(id ?? "", file);
        } catch (error) {
          setHasFailed(true);
          throw error;
        }
      },
      [fileHandler, id]
    ),
    handleProgressStatus: useCallback(
      (isInProgress: boolean) => {
        editor.storage.utility.uploadInProgress = isInProgress;
      },
      [editor]
    ),
    maxFileSize: maxVideoFileSize ?? 0,
    onInvalidFile: useCallback((error: EFileError, _file: File, message: string) => {
      alert(error === EFileError.INVALID_FILE_TYPE ? "Choose an MP4, MOV or WebM video." : message);
    }, []),
    onUpload: (src, file) => updateAttributes({ src, name: file.name }),
  });

  const { draggedInside, onDrop, onDragEnter, onDragLeave } = useDropZone({
    editor,
    getPos,
    type: "video",
    uploader: uploadFile,
  });

  // A new block uploads the file that was dropped, or asks for one
  useEffect(() => {
    const { newBlocks } = editor.storage[ADDITIONAL_EXTENSIONS.VIDEO];
    const newBlock = newBlocks.get(id ?? "");
    if (!newBlock) return;
    newBlocks.delete(id ?? "");
    if (newBlock.file) void uploadFile(newBlock.file);
    else if (!editor.storage.utility.isTouchDevice) inputRef.current?.click();
  }, [editor, id, uploadFile]);

  const canUpload = editor.isEditable && !!maxVideoFileSize && !isUploading;
  const message = isUploading
    ? `Uploading video... ${progress ?? 0}%`
    : hasFailed
      ? "The video could not be uploaded. Try again."
      : canUpload
        ? `Add a video (MP4, MOV or WebM, up to ${Math.floor(maxVideoFileSize / 1024 / 1024)} MB)`
        : "No video yet";

  return (
    <div
      className={cn(
        "video-component flex items-center gap-2 rounded-lg border border-dashed border-subtle bg-layer-3 px-2 py-3 text-tertiary",
        {
          "border-accent-strong bg-layer-3-hover": (selected || draggedInside) && canUpload,
          "text-danger-primary": hasFailed && !isUploading,
        }
      )}
      contentEditable={false}
      onDrop={(event) => void onDrop(event)}
      onDragOver={onDragEnter}
      onDragLeave={onDragLeave}
    >
      <VideoOutline className="size-4 shrink-0" />
      <div role="status" className="min-w-0 flex-1 text-body-sm-medium">
        {message}
      </div>
      {canUpload && (
        <Button
          label="Choose video"
          variant="secondary"
          size="sm"
          stretch="auto"
          onClick={() => inputRef.current?.click()}
        />
      )}
      <input
        ref={inputRef}
        type="file"
        hidden
        multiple
        accept={ACCEPTED_VIDEO_MIME_TYPES.join(",")}
        // so that the same file can be chosen again after a failed upload
        onClick={(event) => {
          event.currentTarget.value = "";
        }}
        onChange={(event) => {
          const filesList = event.target.files;
          const pos = getPos();
          if (!filesList || pos === undefined) return;
          void uploadFirstFileAndInsertRemaining({ editor, filesList, pos, type: "video", uploader: uploadFile });
        }}
      />
    </div>
  );
}
