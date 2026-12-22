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
import type { TContentReview, TReviewDecision } from "@/services/content-review.service";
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
        <span className="text-body-xs-medium text-primary tabular-nums">{review.score}/10</span>
        <ReviewDecisionBadge decision={review.decision} />
        <ReviewPerson userId={review.reviewer_id} />
        <span>{t("content_review.round", { number: review.round })}</span>
        <span>{renderFormattedDate(review.created_at)}</span>
      </div>
      {review.feedback && (
        <p className="text-body-xs-regular break-words whitespace-pre-line text-primary">{review.feedback}</p>
      )}
    </li>
  );
});
