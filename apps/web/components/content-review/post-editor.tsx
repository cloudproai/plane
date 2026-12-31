/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useRef, useState } from "react";
// plane imports
import { Banner } from "@makeplane/propel/components/banner";
import { Button } from "@makeplane/propel/components/button";
import { RadioGroupField, RadioGroupFieldOption } from "@makeplane/propel/components/radio-group-field";
import { TextAreaField } from "@makeplane/propel/components/text-area-field";
import { stringToEmoji } from "@plane/blocks/emoji-icon-picker";
import { EmojiReactionPicker } from "@plane/blocks/emoji-reaction";
import { useTranslation } from "@plane/i18n";
import { cn } from "@plane/utils";
// services
import type { TPostAttachment, TPostContent, TPostDraft } from "@/services/content-review.service";
// local imports
import { PostFiles } from "./post-files";
import { PostLinkFields } from "./post-link-fields";
import { PostPreview } from "./post-preview";
import { countCharacters, MAX_POST_TEXT, usePostAutosave } from "./use-post-autosave";

const ATTACHMENTS: TPostAttachment[] = ["", "images", "video", "document", "link"];

type TAttachmentContent = Pick<TPostContent, "files" | "link_url" | "link_title" | "link_description">;
const NO_ATTACHMENT: TAttachmentContent = { files: [], link_url: "", link_title: "", link_description: "" };

type Props = {
  draft: TPostDraft;
  issueId: string;
  onClose: () => void;
  projectId: string;
  reload: () => Promise<TPostDraft | undefined>;
  save: (content: TPostContent, baseVersion: string) => Promise<TPostDraft>;
  workspaceSlug: string;
};

/** Writes the LinkedIn post. It saves by itself, and the preview shows what LinkedIn will show. */
export function PostEditor(props: Props) {
  const { draft, issueId, onClose, projectId, reload, save, workspaceSlug } = props;
  // states
  const [isEmojiPickerOpen, setIsEmojiPickerOpen] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [isReadingLink, setIsReadingLink] = useState(false);
  const [isClosing, setIsClosing] = useState(false);
  // refs
  // the component library types its text area as an input
  const textRef = useRef<HTMLInputElement>(null);
  // what was attached before, for someone who only looks at the other kinds
  const attachments = useRef<Partial<Record<TPostAttachment, TAttachmentContent>>>({});
  // hooks
  const { t } = useTranslation();
  const { change, content, flush, resolve, status } = usePostAutosave({ draft, reload, save });
  // derived values
  const extraCharacters = countCharacters(content.text) - MAX_POST_TEXT;
  const isTooLong = extraCharacters > 0;
  const isBusy = isUploading || isReadingLink;

  const getStatus = () => {
    if (isUploading) return t("content_review.editor.uploading");
    if (isReadingLink) return t("content_review.editor.reading_link");
    return t(`content_review.editor.status_${status}`);
  };

  const handleTextChange = useCallback((text: string) => change(() => ({ text })), [change]);

  const handleEmoji = (code: string) => {
    const field = textRef.current;
    const emoji = stringToEmoji(code);
    const start = field?.selectionStart ?? content.text.length;
    const end = field?.selectionEnd ?? start;
    handleTextChange(content.text.slice(0, start) + emoji + content.text.slice(end));
    // after React has put the new text into the field
    requestAnimationFrame(() => {
      field?.focus();
      field?.setSelectionRange(start + emoji.length, start + emoji.length);
    });
  };

  const handleAttachmentChange = (attachment: TPostAttachment) =>
    change(({ attachment: previous, files, link_url, link_title, link_description }) => {
      attachments.current[previous] = { files, link_url, link_title, link_description };
      return { attachment, ...(attachments.current[attachment] ?? NO_ATTACHMENT) };
    });

  const handleClose = async () => {
    setIsClosing(true);
    const isStored = await flush();
    setIsClosing(false);
    if (isStored) onClose();
  };

  return (
    <div
      className="space-y-4"
      onBlur={() => {
        void flush();
      }}
    >
      {draft.is_approved && !draft.is_changed_since_approval && (
        <Banner placement="inline" variant="warning" title={t("content_review.editor.approved_hint")} />
      )}
      {status === "conflict" && (
        <Banner
          placement="inline"
          variant="danger"
          title={t("content_review.editor.conflict")}
          actions={
            <>
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                label={t("content_review.editor.use_theirs")}
                onClick={() => resolve(false)}
              />
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                label={t("content_review.editor.keep_mine")}
                onClick={() => resolve(true)}
              />
            </>
          }
        />
      )}
      <div className="space-y-1.5">
        <TextAreaField
          ref={textRef}
          size="lg"
          autoResize
          maxRows={16}
          name="post_text"
          aria-label={t("content_review.editor.text")}
          placeholder={t("content_review.editor.text_placeholder")}
          value={content.text}
          onChange={(e) => handleTextChange(e.target.value)}
          error={isTooLong ? t("content_review.editor.too_long", { count: extraCharacters }) : undefined}
        />
        <div className="flex items-center justify-between gap-2">
          <EmojiReactionPicker
            isOpen={isEmojiPickerOpen}
            handleToggle={setIsEmojiPickerOpen}
            render={<Button variant="ghost" size="sm" stretch="auto" label={t("content_review.editor.emoji")} />}
            onChange={handleEmoji}
          />
          <span
            className={cn("text-caption-md-regular text-tertiary tabular-nums", isTooLong && "text-danger-primary")}
          >
            {countCharacters(content.text)} / {MAX_POST_TEXT}
          </span>
        </div>
      </div>
      <RadioGroupField<TPostAttachment>
        name="post_attachment"
        size="lg"
        density="compact"
        orientation="horizontal"
        label={t("content_review.editor.attachment")}
        value={content.attachment}
        onValueChange={handleAttachmentChange}
        disabled={isBusy}
      >
        {ATTACHMENTS.map((attachment) => (
          <RadioGroupFieldOption
            key={attachment}
            value={attachment}
            label={t(`content_review.editor.attachment_${attachment || "none"}`)}
          />
        ))}
      </RadioGroupField>
      {content.attachment === "link" && (
        <PostLinkFields
          content={content}
          issueId={issueId}
          onChange={change}
          onReadingChange={setIsReadingLink}
          onUploadingChange={setIsUploading}
          projectId={projectId}
          workspaceSlug={workspaceSlug}
        />
      )}
      {content.attachment && content.attachment !== "link" && (
        <PostFiles
          key={content.attachment}
          files={content.files}
          issueId={issueId}
          kind={content.attachment}
          onChange={change}
          onUploadingChange={setIsUploading}
          projectId={projectId}
          workspaceSlug={workspaceSlug}
        />
      )}
      <div className="space-y-2">
        <h3 className="text-body-xs-medium text-secondary">{t("content_review.editor.preview")}</h3>
        <PostPreview issueId={issueId} post={content} projectId={projectId} workspaceSlug={workspaceSlug} />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button
          variant="primary"
          size="sm"
          stretch="auto"
          label={t("content_review.editor.done")}
          onClick={handleClose}
          disabled={isBusy || isTooLong || status === "conflict"}
          loading={isClosing}
        />
        <span role="status" className="text-caption-md-regular text-tertiary">
          {getStatus()}
        </span>
        {status === "failed" && (
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            label={t("content_review.editor.try_again")}
            onClick={() => flush()}
          />
        )}
      </div>
    </div>
  );
}
