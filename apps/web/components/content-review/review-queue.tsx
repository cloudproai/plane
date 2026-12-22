/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
// plane imports
import { Banner } from "@makeplane/propel/components/banner";
import { EmptyStateCompact } from "@plane/blocks/empty-state";
import { Loader } from "@plane/blocks/skeleton";
import { useTranslation } from "@plane/i18n";
import type { IState } from "@plane/types";
import { calculateTimeAgo, cn } from "@plane/utils";
// components
import { ButtonAvatars } from "@/components/dropdowns/member/avatar";
// hooks
import { useProject } from "@/hooks/store/use-project";
// services
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { ReviewDetail } from "./review-detail";
import type { TReviewFormValue } from "./review-form";
import { EMPTY_REVIEW_FORM } from "./review-form";

const contentReviewService = new ContentReviewService();

type Props = {
  /** Unsent scores and feedback per work item, so that looking at another one does not lose them. */
  forms: Record<string, TReviewFormValue>;
  inReviewState: IState;
  onFormsChange: (update: (forms: Record<string, TReviewFormValue>) => Record<string, TReviewFormValue>) => void;
  projectId: string;
  workspaceSlug: string;
};

export const ReviewQueue = observer(function ReviewQueue(props: Props) {
  const { forms, inReviewState, onFormsChange, projectId, workspaceSlug } = props;
  // states
  const [selectedId, setSelectedId] = useState<string | undefined>(undefined);
  // hooks
  const { t } = useTranslation();
  const { getPartialProjectById } = useProject();
  const {
    data: queue,
    error,
    mutate,
  } = useSWR(`CONTENT_REVIEW_QUEUE_${workspaceSlug}_${projectId}_${inReviewState.id}`, () =>
    contentReviewService.fetchQueue(workspaceSlug, projectId)
  );
  // derived values
  const projectIdentifier = getPartialProjectById(projectId)?.identifier;

  if (!queue) {
    if (error)
      return (
        <div className="px-page-x py-5">
          <Banner placement="inline" variant="danger" title={t("content_review.load_error")} />
        </div>
      );
    return (
      <Loader className="w-full space-y-3 px-page-x py-5 md:w-80">
        <Loader.Item height="64px" />
        <Loader.Item height="64px" />
        <Loader.Item height="64px" />
      </Loader>
    );
  }

  if (queue.length === 0)
    return (
      <EmptyStateCompact
        assetKey="page"
        assetClassName="size-20"
        title={t("content_review.queue_empty_title")}
        description={t("content_review.queue_empty_description", { state: inReviewState.name })}
      />
    );

  const selected = queue.find(({ id }) => id === selectedId) ?? queue[0];

  const handleDone = (issueId: string) => {
    const index = queue.findIndex(({ id }) => id === issueId);
    const remaining = queue.filter(({ id }) => id !== issueId);
    setSelectedId((remaining[index] ?? remaining[index - 1])?.id);
    onFormsChange(({ [issueId]: _done, ...rest }) => rest);
    // drop it right away, then check with the server what else has changed
    mutate(remaining, { revalidate: true });
  };

  return (
    <div className="flex size-full min-h-0 flex-col md:flex-row">
      <nav
        aria-label={t("content_review.queue")}
        className="max-h-44 shrink-0 overflow-y-auto border-b border-subtle md:max-h-none md:w-80 md:border-r md:border-b-0"
      >
        <ul>
          {queue.map((item) => (
            <li key={item.id} className="border-b border-subtle last:border-b-0">
              <button
                type="button"
                aria-current={item.id === selected.id ? "true" : undefined}
                onClick={() => setSelectedId(item.id)}
                className={cn(
                  "w-full space-y-1.5 px-page-x py-3 text-left hover:bg-layer-transparent-hover focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent-strong",
                  item.id === selected.id && "bg-layer-transparent-selected"
                )}
              >
                <span className="flex items-center justify-between gap-2 text-caption-md-regular text-tertiary">
                  <span>
                    {projectIdentifier}-{item.sequence_id}
                  </span>
                  <span className="truncate">{calculateTimeAgo(item.in_review_since)}</span>
                </span>
                <span className="line-clamp-2 text-body-xs-medium break-words text-primary">{item.name}</span>
                <span className="flex min-h-5 items-center justify-between gap-2 text-caption-md-regular text-tertiary">
                  {item.writer_ids.length > 0 ? (
                    <ButtonAvatars showTooltip={false} userIds={item.writer_ids} size="xs" />
                  ) : (
                    <span>{t("content_review.no_writer")}</span>
                  )}
                  {item.past_reviews.length > 0 && (
                    <span>{t("content_review.round", { number: item.past_reviews.length + 1 })}</span>
                  )}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </nav>
      <ReviewDetail
        // start the next work item at the top of its draft
        key={selected.id}
        formValue={forms[selected.id] ?? EMPTY_REVIEW_FORM}
        item={selected}
        onDone={() => handleDone(selected.id)}
        onFormChange={(value) => onFormsChange((current) => ({ ...current, [selected.id]: value }))}
        projectId={projectId}
        workspaceSlug={workspaceSlug}
      />
    </div>
  );
});
