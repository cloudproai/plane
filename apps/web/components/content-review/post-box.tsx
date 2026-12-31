/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { Badge } from "@makeplane/propel/components/badge";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { CopyOutline, EditOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { copyTextToClipboard } from "@plane/utils";
// components
import type { TIssueOperations } from "@/components/issues/issue-detail";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
// services
import type { TPostContent, TPostDraft } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { PostEditor } from "./post-editor";
import { getPostFileUrl, PostPreview } from "./post-preview";
import { PostPublishing } from "./post-publishing";
import { usePostDraft } from "./use-post-draft";
import { useReviewSettings } from "./use-review-settings";

const contentReviewService = new ContentReviewService();

type Props = {
  disabled: boolean;
  issueId: string;
  issueOperations: TIssueOperations;
  projectId: string;
  workspaceSlug: string;
};

function PostStatus({ draft }: { draft: TPostDraft }) {
  const { t } = useTranslation();

  if (draft.lock === "published")
    return <Badge size="sm" variant="success" label={t("content_review.box.published")} />;
  if (draft.is_changed_since_approval)
    return <Badge size="sm" variant="warning" label={t("content_review.box.changed")} />;
  if (draft.is_approved) return <Badge size="sm" variant="success" label={t("content_review.box.approved")} />;
  return null;
}

/** The LinkedIn post of a work item: writing it, copying it to post by hand, and publishing it. */
export const PostBox = observer(function PostBox(props: Props) {
  const { disabled, issueId, issueOperations, projectId, workspaceSlug } = props;
  // states
  const [isEditing, setIsEditing] = useState(false);
  // refs
  const wasOut = useRef<boolean | undefined>(undefined);
  // hooks
  const { t } = useTranslation();
  const {
    issue: { getIssueById },
  } = useIssueDetail();
  const { settings, states } = useReviewSettings(workspaceSlug, projectId);
  // derived values
  const stateId = getIssueById(issueId)?.state_id;
  const isSetUp = !!states || !!settings?.published;
  const { data: draft, mutate } = usePostDraft(workspaceSlug, projectId, issueId, isSetUp ? stateId : undefined);

  const save = useCallback(
    async (content: TPostContent, baseVersion: string) => {
      try {
        const next = await contentReviewService.savePostDraft(workspaceSlug, projectId, issueId, content, baseVersion);
        await mutate(next, { revalidate: false });
        return next;
      } catch (error) {
        // it was published in the meantime, so the editor closes
        const code = (error as { code?: string } | undefined)?.code;
        if (code === "post_published" || code === "post_publishing") await mutate();
        throw error;
      }
    },
    [issueId, mutate, projectId, workspaceSlug]
  );
  const reload = useCallback(() => mutate(), [mutate]);

  // the server moves the work item when the post is out, also when someone says that they found it on the page
  const isOut = draft && !!draft.publication?.is_finished;
  useEffect(() => {
    if (wasOut.current === false && isOut) void issueOperations.fetch(workspaceSlug, projectId, issueId);
    wasOut.current = isOut;
  }, [isOut, issueId, issueOperations, projectId, workspaceSlug]);

  if (!draft) return null;
  const canEdit = !disabled && !draft.lock;

  if (!draft.version && !isEditing) {
    if (!canEdit) return null;
    return (
      <div>
        <Button
          variant="secondary"
          size="sm"
          stretch="auto"
          icon={<Icon icon={EditOutline} />}
          label={t("content_review.box.write")}
          onClick={() => setIsEditing(true)}
        />
      </div>
    );
  }

  const handleCopy = async (text: string, message: string) => {
    try {
      await copyTextToClipboard(text);
      setToast({ type: "success", title: t("common.success"), message });
    } catch {
      setToast({ type: "error", title: t("common.error.label"), message: t("content_review.box.copy_error") });
    }
  };

  return (
    // relative, or the hidden inputs of the editor make the page around it scroll, and it moves out of view
    <section className="relative space-y-3 rounded-lg border border-subtle p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-body-sm-semibold text-primary">{t("content_review.box.title")}</h2>
        <PostStatus draft={draft} />
      </div>
      {isEditing && canEdit ? (
        <PostEditor
          draft={draft}
          issueId={issueId}
          onClose={() => setIsEditing(false)}
          projectId={projectId}
          reload={reload}
          save={save}
          workspaceSlug={workspaceSlug}
        />
      ) : (
        <>
          {draft.is_changed_since_approval && !draft.lock && (
            <p className="text-body-xs-regular text-secondary">{t("content_review.box.changed_hint")}</p>
          )}
          <PostPreview issueId={issueId} post={draft} projectId={projectId} workspaceSlug={workspaceSlug} />
          <div className="flex flex-wrap items-center gap-2">
            {canEdit && (
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                icon={<Icon icon={EditOutline} />}
                label={t("content_review.box.edit")}
                onClick={() => setIsEditing(true)}
              />
            )}
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              icon={<Icon icon={CopyOutline} />}
              label={t("content_review.box.copy_text")}
              onClick={() => handleCopy(draft.text, t("content_review.box.text_copied"))}
            />
            {draft.attachment === "link" && draft.link_url && (
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                icon={<Icon icon={CopyOutline} />}
                label={t("content_review.box.copy_link")}
                onClick={() => handleCopy(draft.link_url, t("content_review.box.link_copied"))}
              />
            )}
          </div>
          {draft.attachment !== "link" && draft.files.length > 0 && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-body-xs-regular text-secondary">
              {t("content_review.box.download")}
              {draft.files.map((file) => (
                <span key={file.asset_id} className="max-w-full min-w-0 break-words [&_a]:whitespace-normal">
                  <AnchorButton
                    variant="secondary"
                    size="sm"
                    href={`${getPostFileUrl(workspaceSlug, projectId, issueId, file.asset_id)}?download=1`}
                    label={file.name}
                  />
                </span>
              ))}
            </div>
          )}
          <PostPublishing
            draft={draft}
            issueId={issueId}
            onChange={(next) => (next ? mutate(next, { revalidate: false }) : mutate())}
            projectId={projectId}
            workspaceSlug={workspaceSlug}
          />
        </>
      )}
    </section>
  );
});
