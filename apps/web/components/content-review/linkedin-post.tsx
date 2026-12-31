/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
// plane imports
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { Button } from "@makeplane/propel/components/button";
import { InputField } from "@makeplane/propel/components/input-field";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useMember } from "@/hooks/store/use-member";
// services
import type { TContentPostStatus } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { PostChoices } from "./post-choices";
import { useReviewSettings } from "./use-review-settings";

const contentReviewService = new ContentReviewService();

// what the person can fix in the link itself
const LINK_ERRORS = ["not_linkedin", "not_a_post", "link_used"] as const;

type Props = {
  disabled: boolean;
  issueId: string;
  projectId: string;
  workspaceSlug: string;
};

/**
 * Asks which LinkedIn post belongs to approved work that was published by hand, and shows it once that is known. The
 * post can be picked from the ones that Plane found on the pages, or its link can be pasted.
 */
export const LinkedInPost = observer(function LinkedInPost(props: Props) {
  const { disabled, issueId, projectId, workspaceSlug } = props;
  // states
  const [link, setLink] = useState("");
  const [error, setError] = useState<string | undefined>(undefined);
  const [isEditing, setIsEditing] = useState(false);
  // the id of a picked post while it is saved
  const [pending, setPending] = useState<string | undefined>(undefined);
  // hooks
  const { t } = useTranslation();
  const {
    issue: { getIssueById },
  } = useIssueDetail();
  const { getUserDetails } = useMember();
  const { settings, isAdmin } = useReviewSettings(workspaceSlug, projectId);
  const issue = getIssueById(issueId);
  const {
    data: status,
    isLoading,
    mutate,
  } = useSWR(
    // Plane can add the post while it moves the work item, so another state loads it again
    settings?.published && issue ? ["CONTENT_POST", workspaceSlug, projectId, issueId, issue.state_id] : null,
    ([, slug, project, id]: [string, string, string, string, string | null | undefined]) =>
      contentReviewService.fetchPost(slug, project, id),
    { keepPreviousData: true }
  );
  // derived values
  const post = status?.post;
  const assigneeIds = issue?.assignee_ids ?? [];
  const writerId = post ? post.writer_id : assigneeIds[0];
  const writerName = (writerId && getUserDetails(writerId)?.display_name) || t("unknown_user");

  if (!issue || !status) return null;
  // while it loads, the status is the one from before the move, and Plane may know the post by now
  const isWaiting = !post && !isLoading && status.is_approved && issue.state_id === settings?.published;
  if (!post && (!isWaiting || disabled)) return null;

  const closeForm = () => {
    setLink("");
    setError(undefined);
    setIsEditing(false);
  };

  const run = async (action: string, request: () => Promise<TContentPostStatus>) => {
    setPending(action);
    try {
      await mutate(await request(), { revalidate: false });
      closeForm();
      setToast({
        type: "success",
        title: t("common.success"),
        message: t(action === "remove" ? "content_review.post.removed" : "content_review.post.saved"),
      });
    } catch (requestError) {
      const code = (requestError as { code?: string } | undefined)?.code;
      const linkError = LINK_ERRORS.find((known) => known === code);
      if (linkError) setError(t(`content_review.post.error.${linkError}`));
      else {
        setToast({ type: "error", title: t("common.error.label"), message: t("content_review.post.error.unknown") });
        // someone else may have moved, reviewed or linked it in the meantime
        await mutate();
      }
    } finally {
      setPending(undefined);
    }
  };

  const handleSave = () => {
    if (!link.trim()) return setError(t("content_review.post.needs_link"));
    void run("save", () => contentReviewService.savePost(workspaceSlug, projectId, issueId, { link }));
  };

  const needsOneWriter = !post && assigneeIds.length !== 1;
  const showForm = !disabled && !needsOneWriter && (!post || isEditing);
  // the numbers and points of a connected post go with it, so only an admin corrects a wrong match
  const canChange = !!post && !disabled && (isAdmin || !post.is_connected);

  return (
    <section className="space-y-3 rounded-lg border border-subtle p-4">
      <div className="space-y-1">
        <h2 className="text-body-sm-semibold text-primary">{t("content_review.post.title")}</h2>
        <p className="text-body-xs-regular text-secondary">
          {post && t("content_review.post.counts_for", { name: writerName })}
          {!post &&
            (needsOneWriter
              ? t("content_review.post.ask_for_one_writer")
              : t("content_review.post.ask", { name: writerName }))}
        </p>
        {!post && !needsOneWriter && status.finds_posts && (
          <p className="text-caption-md-regular text-tertiary">{t("content_review.post.finds_posts")}</p>
        )}
      </div>
      {post && (
        <AnchorButton variant="secondary" size="sm" external href={post.link} label={t("content_review.post.open")} />
      )}
      {showForm && (
        <PostChoices
          issueId={issueId}
          onPick={(pagePostId) =>
            run(pagePostId, () =>
              contentReviewService.savePost(workspaceSlug, projectId, issueId, { page_post_id: pagePostId })
            )
          }
          pending={pending}
          projectId={projectId}
          workspaceSlug={workspaceSlug}
        />
      )}
      {showForm && (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            handleSave();
          }}
        >
          <InputField
            size="lg"
            orientation="vertical"
            name="linkedin_link"
            aria-label={t("content_review.post.title")}
            placeholder={t("content_review.post.placeholder")}
            maxLength={2000}
            value={link}
            onChange={(e) => {
              setError(undefined);
              setLink(e.target.value);
            }}
            error={error}
            disabled={!!pending}
          />
          <div className="flex flex-wrap gap-2">
            <Button
              type="submit"
              variant="primary"
              size="sm"
              stretch="auto"
              label={t("content_review.post.save")}
              loading={pending === "save"}
            />
            {post && (
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                label={t("common.cancel")}
                onClick={closeForm}
                disabled={!!pending}
              />
            )}
          </div>
        </form>
      )}
      {canChange && !isEditing && (
        <div className="flex flex-wrap gap-2">
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            label={t("content_review.post.change")}
            onClick={() => setIsEditing(true)}
            disabled={!!pending}
          />
          {isAdmin && (
            <Button
              variant="ghost"
              size="sm"
              stretch="auto"
              label={t("content_review.post.remove")}
              onClick={() => run("remove", () => contentReviewService.removePost(workspaceSlug, projectId, issueId))}
              loading={pending === "remove"}
            />
          )}
        </div>
      )}
    </section>
  );
});
