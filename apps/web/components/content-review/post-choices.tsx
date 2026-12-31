/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import useSWR from "swr";
// plane imports
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";
import { renderFormattedDate } from "@plane/utils";
// services
import type { TPagePost } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";

const contentReviewService = new ContentReviewService();

const FIRST_CHOICES = 3;

/** One post that Plane found on a page: its text, where and when it was posted, and its link. */
export function PagePost({ post }: { post: TPagePost }) {
  const { t } = useTranslation();

  return (
    <div className="min-w-0 space-y-1">
      <p className="line-clamp-3 text-body-xs-regular break-words whitespace-pre-line text-primary">
        {post.text || t("content_review.editor.no_text")}
      </p>
      <div className="flex flex-wrap items-center gap-x-3 text-caption-md-regular text-tertiary">
        <span>{post.page_name}</span>
        <span>{renderFormattedDate(new Date(post.published_at))}</span>
        <AnchorButton
          variant="secondary"
          size="sm"
          external
          href={post.link}
          label={t("content_review.leaderboard.linkedin_post")}
        />
      </div>
    </div>
  );
}

type Props = {
  issueId: string;
  onPick: (pagePostId: string) => void;
  /** What is being saved. */
  pending: string | undefined;
  projectId: string;
  workspaceSlug: string;
};

/** The posts on the pages that could be the one of this work item. Plane never guesses, so a person picks one. */
export function PostChoices(props: Props) {
  const { issueId, onPick, pending, projectId, workspaceSlug } = props;
  // states
  const [showsAll, setShowsAll] = useState(false);
  // hooks
  const { t } = useTranslation();
  const { data: choices } = useSWR(
    ["CONTENT_POST_CHOICES", workspaceSlug, projectId, issueId],
    ([, slug, project, issue]: [string, string, string, string]) =>
      contentReviewService.fetchPostChoices(slug, project, issue)
  );

  // without a connection to LinkedIn there are none, and the link can still be pasted
  if (!choices || choices.length === 0) return null;
  const shown = showsAll ? choices : choices.slice(0, FIRST_CHOICES);

  return (
    <div className="space-y-2">
      <h3 className="text-body-xs-medium text-secondary">{t("content_review.post.choose")}</h3>
      <ul className="divide-y divide-subtle rounded-lg border border-subtle">
        {shown.map((choice) => (
          <li key={choice.id} className="flex flex-wrap items-center justify-between gap-3 p-3">
            <div className="min-w-48 flex-1">
              <PagePost post={choice} />
            </div>
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              label={t("content_review.post.pick")}
              onClick={() => onPick(choice.id)}
              loading={pending === choice.id}
              disabled={!!pending}
            />
          </li>
        ))}
      </ul>
      {shown.length < choices.length && (
        <Button
          variant="ghost"
          size="sm"
          stretch="auto"
          label={t("content_review.post.show_all", { count: choices.length })}
          onClick={() => setShowsAll(true)}
        />
      )}
      <h3 className="text-body-xs-medium text-secondary">{t("content_review.post.or_paste")}</h3>
    </div>
  );
}
