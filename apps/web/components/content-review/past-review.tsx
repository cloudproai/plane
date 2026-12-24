/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// plane imports
import { Badge } from "@makeplane/propel/components/badge";
import { useTranslation } from "@plane/i18n";
import { renderFormattedDate } from "@plane/utils";
// services
import type { TContentReview, TReviewDecision, TReviewQueueItem } from "@/services/content-review.service";
// local imports
import { ReviewPerson } from "./review-person";

type TDecisionBadgeProps = {
  decision: TReviewDecision;
};

export function ReviewDecisionBadge(props: TDecisionBadgeProps) {
  const { decision } = props;
  // hooks
  const { t } = useTranslation();

  return (
    <Badge
      variant={decision === "approved" ? "success" : "warning"}
      size="xs"
      label={t(`content_review.history.${decision}`)}
    />
  );
}

type TReviewScoreProps = {
  review: TContentReview;
};

/** The score, or that it stayed the same because only changes were checked. */
export function ReviewScore(props: TReviewScoreProps) {
  const { review } = props;
  // hooks
  const { t } = useTranslation();

  return (
    <span className="text-body-xs-semibold text-primary tabular-nums">
      {review.is_check ? t("content_review.check.done") : `${review.score}/10`}
    </span>
  );
}

type TReviewStepProps = {
  item: TReviewQueueItem;
};

/** Which look this is: a check of changes, or the second or a later review. Nothing for the first review. */
export function ReviewStep(props: TReviewStepProps) {
  const { item } = props;
  // hooks
  const { t } = useTranslation();

  if (item.past_reviews.length === 0) return null;
  const round = item.past_reviews.filter((review) => !review.is_check).length + 1;
  return (
    <span className="text-tertiary">
      {item.kept_score === null ? t("content_review.round", { number: round }) : t("content_review.check.label")}
    </span>
  );
}

type Props = {
  review: TContentReview;
};

/** One earlier review of the work item that is being reviewed now. */
export const PastReview = observer(function PastReview(props: Props) {
  const { review } = props;
  // hooks
  const { t } = useTranslation();

  return (
    <li className="space-y-1.5 rounded-md border border-subtle p-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-caption-md-regular text-secondary">
        <ReviewScore review={review} />
        <ReviewDecisionBadge decision={review.decision} />
        <ReviewPerson userId={review.reviewer_id} />
        {!review.is_check && <span>{t("content_review.round", { number: review.round })}</span>}
        <span>{renderFormattedDate(review.created_at)}</span>
      </div>
      {review.feedback && (
        <p className="text-body-xs-regular break-words whitespace-pre-line text-primary">{review.feedback}</p>
      )}
    </li>
  );
});
