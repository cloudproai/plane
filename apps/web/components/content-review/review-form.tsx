/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { TextAreaField } from "@makeplane/propel/components/text-area-field";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
// services
import type { TReviewDecision, TReviewQueueItem } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { useReviewSettings } from "./use-review-settings";

const contentReviewService = new ContentReviewService();

export const SCORES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];

export type TReviewFormValue = {
  score: number | undefined;
  feedback: string;
};

export const EMPTY_REVIEW_FORM: TReviewFormValue = { score: undefined, feedback: "" };

type Props = {
  item: TReviewQueueItem;
  onChange: (value: TReviewFormValue) => void;
  /** Called when the work item has left the queue: reviewed here, or by someone else in the meantime. */
  onDone: () => void;
  /** Called when what the reviewer sees is out of date. */
  onRefresh: () => void;
  projectId: string;
  value: TReviewFormValue;
  workspaceSlug: string;
};

export const ReviewForm = observer(function ReviewForm(props: Props) {
  const { item, onChange, onDone, onRefresh, projectId, value, workspaceSlug } = props;
  // states
  const [submitting, setSubmitting] = useState<TReviewDecision | undefined>(undefined);
  const [errors, setErrors] = useState<{ score?: string; feedback?: string }>({});
  // such as when the writer replaced the whole post
  const [wantsNewScore, setWantsNewScore] = useState(value.score !== undefined);
  // hooks
  const { t } = useTranslation();
  const { settings, mutate: refreshSettings } = useReviewSettings(workspaceSlug, projectId);
  // derived values
  const minApprovalScore = settings?.min_approval_score ?? 0;
  // the same piece is not scored twice: after an approval, only the changes need a look
  const isCheck = item.kept_score !== null && !wantsNewScore;
  const isBelowApprovalScore = !isCheck && value.score !== undefined && value.score < minApprovalScore;

  const handleChange = (change: Partial<TReviewFormValue>) => {
    setErrors({});
    onChange({ ...value, ...change });
  };

  const handleSubmit = async (decision: TReviewDecision) => {
    const score = isCheck ? undefined : value.score;
    const feedback = value.feedback.trim();
    if (!isCheck && score === undefined) return setErrors({ score: t("content_review.needs_score") });
    if (decision === "changes_requested" && !feedback)
      return setErrors({ feedback: t("content_review.needs_feedback") });

    setSubmitting(decision);
    try {
      const review = await contentReviewService.submit(workspaceSlug, projectId, item.id, {
        score,
        decision,
        feedback,
        post_version: item.post?.version ?? "",
      });
      setToast({
        type: "success",
        title: t("common.success"),
        message: t(`content_review.toast.${decision}`, { state: review.state_name }),
      });
      onDone();
    } catch (error) {
      const code = (error as { code?: string } | undefined)?.code;
      const hasLeftQueue = code === "not_in_review" || code === "not_found";
      const isNoReviewer = code === "not_a_reviewer";
      const isScoreTooLow = code === "score_too_low";
      const isPostChanged = code === "post_changed";
      // someone gave it a new score in the meantime, so there is none to keep
      const isScoreNeeded = code === "needs_score";
      let message = "content_review.toast.error";
      if (hasLeftQueue) message = "content_review.toast.not_in_review";
      if (isNoReviewer) message = "content_review.toast.not_a_reviewer";
      if (isScoreTooLow) message = "content_review.toast.score_too_low";
      if (isPostChanged) message = "content_review.toast.post_changed";
      if (isScoreNeeded) message = "content_review.needs_score";
      setToast({ type: "error", title: t("common.error.label"), message: t(message) });
      if (hasLeftQueue) onDone();
      if (isPostChanged || isScoreNeeded) onRefresh();
      // an admin changed the settings in the meantime
      if (isNoReviewer || isScoreTooLow) refreshSettings();
    } finally {
      setSubmitting(undefined);
    }
  };

  return (
    <form className="space-y-3" onSubmit={(e) => e.preventDefault()}>
      {isCheck ? (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <p className="text-body-xs-medium text-primary">
            {t("content_review.check.title", { score: item.kept_score })}
          </p>
          <p className="text-caption-md-regular text-tertiary">{t("content_review.check.hint")}</p>
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            label={t("content_review.check.new_score")}
            onClick={() => setWantsNewScore(true)}
            disabled={!!submitting}
          />
        </div>
      ) : (
        <fieldset disabled={!!submitting}>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <legend className="float-left text-body-xs-medium text-primary">{t("content_review.score")}</legend>
            <div className="flex flex-wrap gap-1">
              {SCORES.map((score) => (
                <label
                  key={score}
                  className="relative grid size-8 cursor-pointer place-items-center rounded-md border border-subtle-1 text-body-xs-medium text-secondary tabular-nums hover:bg-layer-transparent-hover has-checked:border-transparent has-checked:bg-accent-primary has-checked:text-on-color has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent-strong"
                >
                  <input
                    type="radio"
                    name={`content-review-score-${item.id}`}
                    className="sr-only"
                    value={score}
                    checked={value.score === score}
                    onChange={() => handleChange({ score })}
                  />
                  {score}
                </label>
              ))}
            </div>
            <p
              role={errors.score ? "alert" : undefined}
              className={
                errors.score ? "text-caption-md-regular text-danger-primary" : "text-caption-md-regular text-tertiary"
              }
            >
              {errors.score ?? t("content_review.score_hint", { min: minApprovalScore })}
            </p>
            {item.kept_score !== null && (
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                label={t("content_review.check.keep_score", { score: item.kept_score })}
                onClick={() => {
                  handleChange({ score: undefined });
                  setWantsNewScore(false);
                }}
              />
            )}
          </div>
        </fieldset>
      )}
      <TextAreaField
        size="lg"
        autoResize
        maxRows={6}
        name="feedback"
        value={value.feedback}
        onChange={(e) => handleChange({ feedback: e.target.value })}
        disabled={!!submitting}
        maxLength={10000}
        placeholder={t(isCheck ? "content_review.check.feedback_placeholder" : "content_review.feedback_placeholder")}
        aria-label={t("content_review.feedback")}
        error={errors.feedback}
      />
      {/* on the left, because toasts cover the bottom right corner and would block the next review */}
      <div className="flex flex-wrap gap-2">
        <Button
          variant="primary"
          size="md"
          stretch="auto"
          label={t(isCheck ? "content_review.check.approve" : "content_review.approve")}
          onClick={() => handleSubmit("approved")}
          loading={submitting === "approved"}
          disabled={isBelowApprovalScore || submitting === "changes_requested"}
        />
        <Button
          variant="secondary"
          size="md"
          stretch="auto"
          label={t("content_review.request_changes")}
          onClick={() => handleSubmit("changes_requested")}
          loading={submitting === "changes_requested"}
          disabled={submitting === "approved"}
        />
      </div>
    </form>
  );
});
