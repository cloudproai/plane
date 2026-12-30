/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { NodeViewWrapper } from "@tiptap/react";
import type { NodeViewProps } from "@tiptap/react";
import { useEffect, useRef, useState } from "react";
// plane imports
import { cn, isValidAssetId } from "@plane/utils";
// extensions
import { ECustomImageStatus } from "@/extensions/custom-image/types";
// local imports
import type { TVideoAttributes, TVideoExtension } from "./types";
import { VideoUploader } from "./uploader";
import { getVideoBlockId } from "./utils";

export type TVideoNodeViewProps = Omit<NodeViewProps, "extension" | "node" | "updateAttributes"> & {
  extension: TVideoExtension;
  node: NodeViewProps["node"] & { attrs: TVideoAttributes };
  updateAttributes: (attributes: Partial<TVideoAttributes>) => void;
};

export function VideoNodeView(props: TVideoNodeViewProps) {
  const { editor, extension, node, selected, updateAttributes } = props;
  const { id, src, name, status } = node.attrs;
  const { fileHandler } = extension.options;
  // states
  const [urls, setUrls] = useState<{ video: string; download: string }>();
  const [hasFailed, setHasFailed] = useState(false);
  // refs
  const videoRef = useRef<HTMLVideoElement>(null);
  const hasTriedToRestore = useRef(false);
  // derived values
  const isCopying = status === ECustomImageStatus.DUPLICATING;

  useEffect(() => {
    setHasFailed(false);
    hasTriedToRestore.current = false;
    if (!src) return setUrls(undefined);
    let isCurrent = true;
    void Promise.all([fileHandler.getAssetSrc(src), fileHandler.getAssetDownloadSrc(src)]).then(([video, download]) => {
      if (isCurrent) setUrls({ video, download });
      return undefined;
    });
    return () => {
      isCurrent = false;
    };
  }, [fileHandler, src]);

  // A pasted video gets its own copy of the file, so that deleting one block never breaks the other
  useEffect(() => {
    if (!isCopying || !src || !editor.isEditable) return;
    const copyFile = async () => {
      try {
        // the src comes from stored content, so only a plain asset id may be copied
        if (!isValidAssetId(src)) throw new Error("The source of the video is not an asset id");
        const newSrc = await fileHandler.duplicate(src).catch(async () => {
          // cutting the video has deleted its file
          await fileHandler.restore(src);
          return fileHandler.duplicate(src);
        });
        updateAttributes({ src: newSrc, status: null });
      } catch (error) {
        console.error("Error while copying a video:", error);
        updateAttributes({ status: ECustomImageStatus.DUPLICATION_FAILED });
      }
    };
    void copyFile();
    // only when a copy is asked for: the other values change on every keystroke
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isCopying, src]);

  // Undoing the removal of a block brings back a file that was deleted
  const handleError = async () => {
    if (!src || hasTriedToRestore.current) return setHasFailed(true);
    hasTriedToRestore.current = true;
    try {
      await fileHandler.restore(src);
      videoRef.current?.load();
    } catch {
      setHasFailed(true);
    }
  };

  return (
    <NodeViewWrapper key={id} id={id ? getVideoBlockId(id) : undefined} className="my-2">
      {!src ? (
        <VideoUploader {...props} />
      ) : hasFailed || status === ECustomImageStatus.DUPLICATION_FAILED ? (
        <div
          className={cn(
            "video-component flex items-center gap-2 rounded-lg border border-dashed border-subtle bg-layer-3 px-2 py-3 text-body-sm-medium text-tertiary",
            { "border-accent-strong": selected }
          )}
          contentEditable={false}
        >
          <span className="min-w-0 flex-1 truncate">
            This video cannot be {hasFailed ? "played here" : "copied"}
            {name && `: ${name}`}
          </span>
          {urls?.download && (
            <a href={urls.download} target="_blank" rel="noreferrer noopener" className="text-accent-primary">
              Download
            </a>
          )}
        </div>
      ) : isCopying || !urls ? (
        <div className="video-component aspect-video w-full max-w-lg animate-pulse rounded-md bg-layer-1" />
      ) : (
        // oxlint-disable-next-line jsx-a11y/media-has-caption -- people upload their own videos, without captions
        <video
          ref={videoRef}
          src={urls.video}
          controls
          preload="metadata"
          aria-label={name ?? "Video"}
          onError={() => void handleError()}
          className={cn("video-component block max-h-128 max-w-full rounded-md bg-layer-1", {
            "outline-2 outline-accent-strong": selected && editor.isEditable,
          })}
        />
      )}
    </NodeViewWrapper>
  );
}
