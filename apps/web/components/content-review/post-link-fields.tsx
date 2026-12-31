/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { InputField } from "@makeplane/propel/components/input-field";
import { TextAreaField } from "@makeplane/propel/components/text-area-field";
import { useTranslation } from "@plane/i18n";
// services
import type { TPostContent } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { PostFiles } from "./post-files";

const contentReviewService = new ContentReviewService();

const HAS_SCHEME = /^[a-z][a-z\d+.-]*:\/\//i;

type Props = {
  content: TPostContent;
  issueId: string;
  onChange: (update: (content: TPostContent) => Partial<TPostContent>) => void;
  onReadingChange: (isReading: boolean) => void;
  onUploadingChange: (isUploading: boolean) => void;
  projectId: string;
  workspaceSlug: string;
};

/** The web page of the post. Plane reads its card, and the writer can change it. */
export function PostLinkFields(props: Props) {
  const { content, issueId, onChange, onReadingChange, onUploadingChange, projectId, workspaceSlug } = props;
  // states
  const [url, setUrl] = useState(content.link_url);
  const [error, setError] = useState<string | undefined>(undefined);
  const [isReading, setIsReading] = useState(false);
  // hooks
  const { t } = useTranslation();

  const typed = url.trim();
  const address = !typed || HAS_SCHEME.test(typed) ? typed : `https://${typed}`;

  const handleRead = async () => {
    if (isReading) return;
    if (!address) return setError(t("content_review.editor.link_error.empty"));
    setUrl(address);
    setError(undefined);
    setIsReading(true);
    onReadingChange(true);
    try {
      const { title, description, file } = await contentReviewService.readLink(
        workspaceSlug,
        projectId,
        issueId,
        address
      );
      onChange(() => ({
        link_url: address,
        link_title: title,
        link_description: description,
        files: file ? [{ ...file, alt_text: "" }] : [],
      }));
      if (!title) setError(t("content_review.editor.link_error.no_title"));
    } catch (requestError) {
      const code = (requestError as { code?: string } | undefined)?.code;
      if (code === "page_not_read") {
        // some web pages only open for people, so the writer describes them
        onChange((current) =>
          current.link_url === address ? {} : { link_url: address, link_title: "", link_description: "", files: [] }
        );
        setError(t("content_review.editor.link_error.page_not_read"));
      } else setError(t("content_review.editor.link_error.invalid"));
    } finally {
      setIsReading(false);
      onReadingChange(false);
    }
  };

  return (
    <div className="space-y-3">
      <form
        className="flex flex-wrap items-start gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void handleRead();
        }}
      >
        <div className="min-w-48 flex-1">
          <InputField
            size="lg"
            orientation="vertical"
            name="post_link"
            aria-label={t("content_review.editor.link")}
            placeholder={t("content_review.editor.link_placeholder")}
            maxLength={2000}
            value={url}
            onChange={(e) => {
              setError(undefined);
              setUrl(e.target.value);
            }}
            // an address that nobody read is not part of the post, and would get lost
            onBlur={() => {
              if (address && address !== content.link_url && !error) void handleRead();
            }}
            error={error}
            disabled={isReading}
          />
        </div>
        <Button
          type="submit"
          variant="secondary"
          size="md"
          stretch="auto"
          label={t("content_review.editor.read_link")}
          loading={isReading}
        />
      </form>
      {content.link_url && (
        <>
          <InputField
            size="lg"
            orientation="vertical"
            name="post_link_title"
            label={t("content_review.editor.link_title")}
            maxLength={400}
            value={content.link_title}
            onChange={(e) => onChange(() => ({ link_title: e.target.value }))}
          />
          <TextAreaField
            size="lg"
            autoResize
            maxRows={4}
            name="post_link_description"
            label={t("content_review.editor.link_description")}
            maxLength={4000}
            value={content.link_description}
            onChange={(e) => onChange(() => ({ link_description: e.target.value }))}
          />
          <PostFiles
            files={content.files}
            issueId={issueId}
            kind="link"
            onChange={onChange}
            onUploadingChange={onUploadingChange}
            projectId={projectId}
            workspaceSlug={workspaceSlug}
          />
        </>
      )}
    </div>
  );
}
