/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useRef, useState } from "react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { InputField } from "@makeplane/propel/components/input-field";
import { LinearProgress } from "@makeplane/propel/components/linear-progress";
import { ArrowDownOutline, ArrowUpOutline, DeleteOutline, FileOutline, UploadOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import { convertBytesToSize } from "@plane/utils";
// services
import type { TPostAttachment, TPostContent, TPostFile } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { getPostFileUrl } from "./post-preview";

const contentReviewService = new ContentReviewService();

type TFileKind = Exclude<TPostAttachment, "">;

const IMAGE_TYPES = { gif: "image/gif", jpeg: "image/jpeg", jpg: "image/jpeg", png: "image/png" };
const FILE_TYPES: Record<TFileKind, Record<string, string>> = {
  images: IMAGE_TYPES,
  video: { mp4: "video/mp4" },
  document: {
    doc: "application/msword",
    docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    pdf: "application/pdf",
    ppt: "application/vnd.ms-powerpoint",
    pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  },
  link: IMAGE_TYPES,
};
const MAX_FILES: Record<TFileKind, number> = { images: 20, video: 1, document: 1, link: 1 };

const FILE_ERRORS = [
  "file_missing",
  "file_unreadable",
  "no_duration",
  "storage_error",
  "too_large",
  "too_many_frames",
  "too_many_pages",
  "too_many_pixels",
  "too_small",
  "video_too_long",
  "video_too_short",
  "wrong_type",
] as const;

type TUpload = { id: string; name: string; percent: number };

type Props = {
  files: TPostFile[];
  issueId: string;
  kind: TFileKind;
  onChange: (update: (content: TPostContent) => Partial<TPostContent>) => void;
  onUploadingChange: (isUploading: boolean) => void;
  projectId: string;
  workspaceSlug: string;
};

/** Uploads the files of a post one by one. The API checks each of them against LinkedIn's rules. */
export function PostFiles(props: Props) {
  const { files, issueId, kind, onChange, onUploadingChange, projectId, workspaceSlug } = props;
  // states
  const [uploads, setUploads] = useState<TUpload[]>([]);
  const [errors, setErrors] = useState<string[]>([]);
  // refs
  const inputRef = useRef<HTMLInputElement>(null);
  // hooks
  const { t } = useTranslation();
  // derived values
  const maxFiles = MAX_FILES[kind];
  const isUploading = uploads.length > 0;
  const isFull = files.length + uploads.length >= maxFiles;

  const addError = (name: string, error: unknown) => {
    const code = (error as { code?: string } | undefined)?.code;
    const reason = FILE_ERRORS.find((known) => known === code) ?? "unknown";
    // the limits differ per kind of file
    const key = reason === "wrong_type" || reason === "too_large" ? (`${reason}_${kind}` as const) : reason;
    setErrors((current) => [...current, `${name}: ${t(`content_review.editor.file_error.${key}`)}`]);
  };

  const handleAdd = async (chosen: File[]) => {
    const accepted = chosen.slice(0, maxFiles - files.length);
    setErrors(accepted.length < chosen.length ? [t("content_review.editor.too_many_files", { count: maxFiles })] : []);
    const queue = accepted.map((file) => ({ id: crypto.randomUUID(), file }));
    setUploads(queue.map(({ id, file }) => ({ id, name: file.name, percent: 0 })));
    onUploadingChange(true);

    for (const { id, file } of queue) {
      const type = FILE_TYPES[kind][file.name.split(".").pop()?.toLowerCase() ?? ""];
      try {
        if (!type) throw { code: "wrong_type" };
        // oxlint-disable-next-line no-await-in-loop -- one after the other keeps their order, and videos are large
        const added = await contentReviewService.uploadPostFile(workspaceSlug, projectId, issueId, {
          attachment: kind,
          file,
          type,
          onProgress: (percent) =>
            setUploads((current) => current.map((upload) => (upload.id === id ? { ...upload, percent } : upload))),
        });
        onChange((content) => ({ files: [...content.files, added] }));
      } catch (error) {
        addError(file.name, error);
      }
      setUploads((current) => current.filter((upload) => upload.id !== id));
    }
    onUploadingChange(false);
  };

  const handleMove = (index: number, step: -1 | 1) =>
    onChange((content) => {
      const moved = [...content.files];
      [moved[index], moved[index + step]] = [moved[index + step], moved[index]];
      return { files: moved };
    });

  return (
    <div className="space-y-2">
      {files.length > 0 && (
        <ul className="divide-y divide-subtle rounded-lg border border-subtle">
          {files.map((file, index) => (
            <li key={file.asset_id} className="flex items-start gap-3 p-3">
              {file.type.startsWith("image/") ? (
                <img
                  src={getPostFileUrl(workspaceSlug, projectId, issueId, file.asset_id)}
                  alt=""
                  className="size-14 shrink-0 rounded-md bg-layer-1 object-cover"
                />
              ) : (
                <span className="grid size-14 shrink-0 place-items-center rounded-md bg-layer-1 text-secondary">
                  <Icon icon={FileOutline} />
                </span>
              )}
              <div className="min-w-0 flex-1 space-y-1.5">
                <p className="text-body-xs-medium break-words text-primary">
                  {file.name}{" "}
                  <span className="text-caption-md-regular text-tertiary">{convertBytesToSize(file.size)}</span>
                </p>
                {kind !== "link" && (
                  <InputField
                    size="lg"
                    orientation="vertical"
                    name={`alt_text_${file.asset_id}`}
                    aria-label={t(
                      kind === "images" ? "content_review.editor.alt_text_for" : "content_review.editor.file_title_for",
                      { name: file.name }
                    )}
                    placeholder={t(
                      kind === "images" ? "content_review.editor.alt_text" : "content_review.editor.file_title"
                    )}
                    maxLength={1000}
                    value={file.alt_text}
                    onChange={(e) =>
                      onChange((content) => ({
                        files: content.files.map((other) =>
                          other.asset_id === file.asset_id ? { ...other, alt_text: e.target.value } : other
                        ),
                      }))
                    }
                  />
                )}
              </div>
              <div className="flex shrink-0">
                {files.length > 1 && (
                  <>
                    <IconButton
                      variant="ghost"
                      size="sm"
                      icon={<Icon icon={ArrowUpOutline} />}
                      aria-label={t("content_review.editor.move_up", { name: file.name })}
                      onClick={() => handleMove(index, -1)}
                      disabled={index === 0}
                    />
                    <IconButton
                      variant="ghost"
                      size="sm"
                      icon={<Icon icon={ArrowDownOutline} />}
                      aria-label={t("content_review.editor.move_down", { name: file.name })}
                      onClick={() => handleMove(index, 1)}
                      disabled={index === files.length - 1}
                    />
                  </>
                )}
                <IconButton
                  variant="ghost"
                  size="sm"
                  icon={<Icon icon={DeleteOutline} />}
                  aria-label={t("content_review.editor.remove_file", { name: file.name })}
                  onClick={() =>
                    onChange((content) => ({
                      files: content.files.filter(({ asset_id: assetId }) => assetId !== file.asset_id),
                    }))
                  }
                />
              </div>
            </li>
          ))}
        </ul>
      )}
      {uploads.map(({ id, name, percent }) => (
        <div key={id} className="space-y-1">
          <p className="text-body-xs-regular break-words text-secondary">
            {percent < 100 ? name : t("content_review.editor.checking", { name })}
          </p>
          <LinearProgress aria-label={name} size="sm" variant="brand" value={percent} indeterminate={percent === 100} />
        </div>
      ))}
      {errors.length > 0 && (
        <ul role="alert" className="space-y-1 text-caption-md-regular break-words text-danger-primary">
          {errors.map((error) => (
            <li key={error}>{error}</li>
          ))}
        </ul>
      )}
      <input
        ref={inputRef}
        type="file"
        className="hidden"
        data-testid="post-file-input"
        accept={Object.keys(FILE_TYPES[kind])
          .map((extension) => `.${extension}`)
          .join(",")}
        multiple={maxFiles > 1}
        onChange={(e) => {
          const chosen = Array.from(e.target.files ?? []);
          // so that the same file can be chosen again
          e.target.value = "";
          if (chosen.length > 0) void handleAdd(chosen);
        }}
      />
      {!isFull && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            icon={<Icon icon={UploadOutline} />}
            label={t(`content_review.editor.add_${kind}`)}
            onClick={() => inputRef.current?.click()}
            disabled={isUploading}
          />
          <span className="text-caption-md-regular text-tertiary">{t(`content_review.editor.limits_${kind}`)}</span>
        </div>
      )}
    </div>
  );
}
