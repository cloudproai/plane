/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { Banner } from "@makeplane/propel/components/banner";
import { Tab, Tabs, TabsList } from "@makeplane/propel/components/tabs";
import { useTranslation } from "@plane/i18n";
import { calculateTimeAgo, generateWorkItemLink } from "@plane/utils";
// hooks
import { useProject } from "@/hooks/store/use-project";
// services
import type { TReviewQueueItem } from "@/services/content-review.service";
// local imports
import { ReviewDraftViewer } from "./draft-viewer";
import { PastReview, ReviewStep } from "./past-review";
import { PostPreview } from "./post-preview";
import type { TReviewFormValue } from "./review-form";
import { ReviewForm } from "./review-form";
import { ReviewPerson } from "./review-person";
import { useReviewSettings } from "./use-review-settings";

type Props = {
  formValue: TReviewFormValue;
  item: TReviewQueueItem;
  onDone: () => void;
  onFormChange: (value: TReviewFormValue) => void;
  onRefresh: () => void;
  projectId: string;
  workspaceSlug: string;
};

/** The selected work item: who wrote it, its drafts, what was said before, and the review form. */
export const ReviewDetail = observer(function ReviewDetail(props: Props) {
  const { formValue, item, onDone, onFormChange, onRefresh, projectId, workspaceSlug } = props;
  // states
  const [selectedPageId, setSelectedPageId] = useState<string | undefined>(undefined);
  // hooks
  const { t } = useTranslation();
  const { getPartialProjectById } = useProject();
  const { settings } = useReviewSettings(workspaceSlug, projectId);
  // derived values
  const projectIdentifier = getPartialProjectById(projectId)?.identifier;
  const draft =
    item.drafts.find(({ page_id }) => page_id === selectedPageId) ??
    item.drafts.find(({ status }) => status === "available") ??
    item.drafts[0];

  return (
    // on a phone the form follows the draft, elsewhere it stays in view below it
    <section
      className="flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto md:overflow-y-hidden"
      aria-label={item.name}
    >
      <div className="md:min-h-0 md:flex-1 md:overflow-y-auto">
        <div className="mx-auto max-w-4xl space-y-6 px-page-x py-5">
          <header className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-caption-md-regular text-tertiary">
              <span>
                {projectIdentifier}-{item.sequence_id}
              </span>
              <AnchorButton
                variant="secondary"
                size="sm"
                external
                href={generateWorkItemLink({
                  workspaceSlug,
                  projectId,
                  issueId: item.id,
                  projectIdentifier,
                  sequenceId: item.sequence_id,
                })}
                label={t("content_review.open_work_item")}
              />
            </div>
            <h1 className="text-h5-semibold break-words text-primary">{item.name}</h1>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-body-xs-regular text-secondary">
              {item.writer_ids.length > 0
                ? item.writer_ids.map((userId) => <ReviewPerson key={userId} userId={userId} />)
                : t("content_review.no_writer")}
              <span className="text-tertiary">
                {t("content_review.sent", { time: calculateTimeAgo(item.in_review_since) })}
              </span>
              <ReviewStep item={item} />
            </div>
          </header>

          {item.past_reviews.length > 0 && (
            <div className="space-y-2">
              <h2 className="text-body-xs-medium text-secondary">{t("content_review.earlier_reviews")}</h2>
              <ul className="space-y-2">
                {item.past_reviews.map((review) => (
                  <PastReview key={review.id} review={review} />
                ))}
              </ul>
            </div>
          )}

          {item.post && (
            <div className="space-y-2">
              <h2 className="text-body-xs-medium text-secondary">{t("content_review.box.title")}</h2>
              <PostPreview issueId={item.id} post={item.post} projectId={projectId} workspaceSlug={workspaceSlug} />
            </div>
          )}

          {item.external_links.length > 0 && (
            <div className="space-y-2">
              <h2 className="text-body-xs-medium text-secondary">{t("content_review.other_links")}</h2>
              <ul className="space-y-1">
                {item.external_links.map((link) => (
                  <li key={link.url} className="flex min-w-0">
                    <AnchorButton variant="primary" size="sm" external href={link.url} label={link.title || link.url} />
                  </li>
                ))}
              </ul>
            </div>
          )}

          {item.drafts.length > 1 && (
            <div className="overflow-x-auto border-b border-subtle">
              <Tabs variant="underline" value={draft.page_id} onValueChange={(pageId) => setSelectedPageId(pageId)}>
                <TabsList>
                  {item.drafts.map(({ page_id, title }) => (
                    <Tab key={page_id} value={page_id} label={title || t("content_review.draft.untitled")} />
                  ))}
                </TabsList>
              </Tabs>
            </div>
          )}
          {draft ? (
            <ReviewDraftViewer key={draft.page_id} draft={draft} projectId={projectId} workspaceSlug={workspaceSlug} />
          ) : (
            item.external_links.length === 0 &&
            !item.post && <Banner placement="inline" variant="warning" title={t("content_review.draft.none")} />
          )}
        </div>
      </div>
      <div className="shrink-0 border-t border-subtle bg-surface-1">
        <div className="mx-auto max-w-4xl px-page-x py-4">
          {settings?.can_review ? (
            <ReviewForm
              item={item}
              onChange={onFormChange}
              onDone={onDone}
              onRefresh={onRefresh}
              projectId={projectId}
              value={formValue}
              workspaceSlug={workspaceSlug}
            />
          ) : (
            // an admin who is not one of the chosen reviewers
            <p className="text-body-xs-regular text-secondary">{t("content_review.reviewers_only")}</p>
          )}
        </div>
      </div>
    </section>
  );
});
