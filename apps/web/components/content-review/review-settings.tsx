/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { uniq } from "lodash-es";
import { observer } from "mobx-react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { InputField } from "@makeplane/propel/components/input-field";
import { SelectField } from "@makeplane/propel/components/select-field";
import { SwitchField } from "@makeplane/propel/components/switch-field";
import { StateGroupIcon } from "@plane/blocks/icons";
import { setToast } from "@plane/blocks/toast";
import { EIconSize } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import type { IState, TStateGroups } from "@plane/types";
// components
import { ButtonAvatars } from "@/components/dropdowns/member/avatar";
// hooks
import { useMember } from "@/hooks/store/use-member";
import { useProjectState } from "@/hooks/store/use-project-state";
// services
import type { TReviewSettingsPayload, TReviewStep, TReviewStepStates } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { LinkedInConnection } from "./linkedin-connection";
import { PointsFields } from "./points-fields";
import { SCORES } from "./review-form";
import { formatHour, useReviewSettings } from "./use-review-settings";
import { ZohoConnection } from "./zoho-connection";

const contentReviewService = new ContentReviewService();

// the API refuses the other groups too: only approved work can be finished
const OPEN_GROUPS: TStateGroups[] = ["backlog", "unstarted", "started"];
const APPROVED_GROUPS: TStateGroups[] = [...OPEN_GROUPS, "completed"];
const REVIEW_STEPS: { step: TReviewStep; groups: TStateGroups[] }[] = [
  { step: "in_review", groups: OPEN_GROUPS },
  { step: "ready_to_publish", groups: APPROVED_GROUPS },
  { step: "changes_requested", groups: OPEN_GROUPS },
];

type TPointsKind = "score_points" | "impression_points" | "engagement_points" | "lead_points";
const POINTS_KINDS: TPointsKind[] = ["score_points", "impression_points", "engagement_points", "lead_points"];
// the same levels as in the API. A post below the first one has its own number of points.
const IMPRESSION_LEVELS = ["100", "500", "1,000", "2,500", "5,000"];
const ENGAGEMENT_LEVELS = ["2%", "4%", "6%"];

const HOURS = Array.from({ length: 24 }, (_, hour) => ({ value: String(hour), label: formatHour(hour) }));

const MAX_POINTS = 1000;
const MAX_WEEKLY_LIMIT = 100;

const isWholeNumber = (text: string, min: number, max: number) =>
  /^\d+$/.test(text) && Number(text) >= min && Number(text) <= max;

function StateIcon({ state }: { state: IState }) {
  return <StateGroupIcon stateGroup={state.group} color={state.color} size={EIconSize.LG} />;
}

type Props = {
  /** How connecting to LinkedIn went, when the person comes back from there. */
  linkedInResult: string | null;
  projectId: string;
  workspaceSlug: string;
};

/**
 * Lets a project admin choose who reviews, which states reviews use, what needs an approval, and how work earns
 * points on the leaderboard.
 */
export const ReviewSettings = observer(function ReviewSettings(props: Props) {
  const { linkedInResult, projectId, workspaceSlug } = props;
  // states
  const [changes, setChanges] = useState<Partial<TReviewSettingsPayload>>({});
  // as typed, because a number that is being changed can be empty for a moment
  const [pointTexts, setPointTexts] = useState<Partial<Record<TPointsKind, string[]>>>({});
  const [weeklyLimitText, setWeeklyLimitText] = useState<string | undefined>(undefined);
  const [errors, setErrors] = useState<Partial<Record<TReviewStep | TPointsKind | "weekly_limit", string>>>({});
  const [isSaving, setIsSaving] = useState(false);
  // hooks
  const { t } = useTranslation();
  const { getProjectStates } = useProjectState();
  const {
    getUserDetails,
    project: { getProjectMemberIds },
  } = useMember();
  const { settings, mutate } = useReviewSettings(workspaceSlug, projectId);
  // derived values
  const projectStates = getProjectStates(projectId) ?? [];
  // without guests, who cannot review
  const memberIds = getProjectMemberIds(projectId, false);
  const reviewerIds = changes.reviewer_ids ?? settings?.reviewer_ids ?? [];
  const minApprovalScore = changes.min_approval_score ?? settings?.min_approval_score ?? SCORES[0];
  const canAdminsSkip = changes.admins_can_skip_review ?? settings?.admins_can_skip_review ?? true;
  const fields = REVIEW_STEPS.map(({ step, groups }) => {
    const options = projectStates.filter(({ group }) => groups.includes(group));
    const stateId = changes[step] ?? settings?.[step];
    return { step, options, selected: options.find(({ id }) => id === stateId) };
  });
  const selectedIds = Object.fromEntries(fields.map(({ step, selected }) => [step, selected?.id])) as Partial<
    Record<TReviewStep, string>
  >;
  // work must be able to enter a review and to come back from it, and new work starts in the default state
  const approvalOptions = projectStates.filter(
    ({ id, default: isDefault }) =>
      id === selectedIds.ready_to_publish ||
      (id !== selectedIds.in_review && id !== selectedIds.changes_requested && !isDefault)
  );
  const approvalStateIds = (changes.approval_state_ids ?? settings?.approval_state_ids ?? []).filter((stateId) =>
    approvalOptions.some(({ id }) => id === stateId)
  );
  // approved work that waits for a review or for changes is not on LinkedIn
  const publishedOptions = projectStates.filter(
    ({ id, group }) =>
      APPROVED_GROUPS.includes(group) && id !== selectedIds.in_review && id !== selectedIds.changes_requested
  );
  const publishedId = changes.published ?? settings?.published;
  const publishedState = publishedOptions.find(({ id }) => id === publishedId);
  const getPoints = (kind: TPointsKind) => pointTexts[kind] ?? (settings?.[kind] ?? []).map(String);
  const getLevelLabels = (levels: string[]) => [
    t("content_review.settings.under_level", { level: levels[0] }),
    ...levels.map((level) => t("content_review.settings.from_level", { level })),
  ];
  const refreshHour = changes.refresh_hour ?? settings?.refresh_hour ?? 9;
  const weeklyLimit = weeklyLimitText ?? String(settings?.weekly_limit ?? "");

  const handleChange = (change: Partial<TReviewSettingsPayload>) => {
    setErrors({});
    setChanges((current) => ({ ...current, ...change }));
  };

  const handlePointsChange = (kind: TPointsKind) => (index: number, text: string) => {
    setErrors({});
    setPointTexts((current) => ({
      ...current,
      [kind]: getPoints(kind).map((previous, other) => (other === index ? text : previous)),
    }));
  };

  const handleStepChange = (step: TReviewStep, stateId: string) => {
    if (step !== "ready_to_publish") return handleChange({ [step]: stateId });
    // the state after approval always needs an approval itself, so the list follows it
    const previousId = selectedIds.ready_to_publish;
    handleChange({
      ready_to_publish: stateId,
      approval_state_ids:
        approvalStateIds.length > 0 ? uniq([stateId, ...approvalStateIds.filter((id) => id !== previousId)]) : [],
    });
  };

  const handleApprovalStatesChange = (stateIds: string[]) => {
    const afterApprovalId = selectedIds.ready_to_publish;
    handleChange({
      approval_state_ids: stateIds.length > 0 && afterApprovalId ? uniq([afterApprovalId, ...stateIds]) : stateIds,
    });
  };

  const handleSave = async () => {
    const nextErrors: typeof errors = {};
    for (const { step, selected } of fields) {
      if (!selected) nextErrors[step] = t("content_review.settings.needs_state");
      else if (fields.some((other) => other.step !== step && other.selected?.id === selected.id))
        nextErrors[step] = t("content_review.settings.different_states");
    }
    for (const kind of POINTS_KINDS)
      if (!getPoints(kind).every((text) => isWholeNumber(text, 0, MAX_POINTS)))
        nextErrors[kind] = t("content_review.settings.points_error");
    if (!isWholeNumber(weeklyLimit, 1, MAX_WEEKLY_LIMIT))
      nextErrors.weekly_limit = t("content_review.settings.weekly_limit_error");
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return;

    setIsSaving(true);
    try {
      const saved = await contentReviewService.updateSettings(workspaceSlug, projectId, {
        // every step has a state, or there would be errors
        ...(selectedIds as TReviewStepStates),
        reviewer_ids: reviewerIds,
        min_approval_score: minApprovalScore,
        approval_state_ids: approvalStateIds,
        admins_can_skip_review: canAdminsSkip,
        published: publishedState?.id,
        score_points: getPoints("score_points").map(Number),
        impression_points: getPoints("impression_points").map(Number),
        engagement_points: getPoints("engagement_points").map(Number),
        lead_points: getPoints("lead_points").map(Number),
        weekly_limit: Number(weeklyLimit),
        refresh_hour: refreshHour,
      });
      await mutate(saved, { revalidate: false });
      setChanges({});
      setPointTexts({});
      setWeeklyLimitText(undefined);
      setToast({ type: "success", title: t("common.success"), message: t("content_review.settings.success") });
    } catch {
      setToast({ type: "error", title: t("common.error.label"), message: t("content_review.settings.error") });
      // a state may have been deleted or regrouped in the meantime
      await mutate();
    } finally {
      setIsSaving(false);
    }
  };

  return (
    // relative, or the hidden inputs of the fields make the page around it scroll, and it moves out of view
    <div className="relative size-full overflow-y-auto">
      <form className="max-w-xl space-y-6 px-page-x py-5" onSubmit={(e) => e.preventDefault()}>
        <p className="text-body-xs-regular text-secondary">{t("content_review.settings.description")}</p>
        <SelectField<string, true>
          multiple
          name="reviewers"
          size="lg"
          label={t("content_review.settings.reviewers")}
          hint={t("content_review.settings.reviewers_hint")}
          placeholder={t("content_review.settings.reviewers_placeholder")}
          value={memberIds ? reviewerIds : []}
          onValueChange={(userIds) => handleChange({ reviewer_ids: userIds })}
          options={(memberIds ?? []).map((userId) => ({
            value: userId,
            label: getUserDetails(userId)?.display_name || t("unknown_user"),
            icon: <ButtonAvatars showTooltip={false} userIds={userId} size="xs" />,
          }))}
          disabled={isSaving || !memberIds}
        />
        <SelectField<string>
          name="min_approval_score"
          size="lg"
          label={t("content_review.settings.min_approval_score")}
          hint={t("content_review.settings.min_approval_score_hint")}
          value={String(minApprovalScore)}
          onValueChange={(score) => {
            if (score) handleChange({ min_approval_score: Number(score) });
          }}
          options={SCORES.map((score) => ({ value: String(score), label: String(score) }))}
          disabled={isSaving}
        />
        {fields.map(({ step, options, selected }) => (
          <SelectField<string>
            key={step}
            name={step}
            size="lg"
            label={t(`content_review.settings.${step}`)}
            hint={t(`content_review.settings.${step}_hint`)}
            error={errors[step]}
            placeholder={t("content_review.settings.needs_state")}
            icon={selected ? <StateIcon state={selected} /> : undefined}
            value={selected?.id ?? null}
            onValueChange={(stateId) => {
              if (stateId) handleStepChange(step, stateId);
            }}
            options={options.map((state) => ({
              value: state.id,
              label: state.name,
              icon: <StateIcon state={state} />,
            }))}
            disabled={isSaving}
          />
        ))}
        <SelectField<string, true>
          multiple
          name="approval_states"
          size="lg"
          label={t("content_review.settings.approval_states")}
          hint={t("content_review.settings.approval_states_hint")}
          placeholder={t("content_review.settings.approval_states_placeholder")}
          value={approvalStateIds}
          onValueChange={handleApprovalStatesChange}
          options={approvalOptions.map((state) => ({
            value: state.id,
            label: state.name,
            icon: <StateIcon state={state} />,
          }))}
          disabled={isSaving}
        />
        {approvalStateIds.length > 0 && (
          <SwitchField
            name="admins_can_skip_review"
            size="lg"
            switchSize="md"
            label={t("content_review.settings.admins_can_skip_review")}
            description={t("content_review.settings.admins_can_skip_review_hint")}
            checked={canAdminsSkip}
            onCheckedChange={(checked) => handleChange({ admins_can_skip_review: checked })}
            disabled={isSaving}
          />
        )}
        <h2 className="border-t border-subtle pt-6 text-body-sm-semibold text-primary">
          {t("content_review.settings.leaderboard")}
        </h2>
        <SelectField<string>
          name="published"
          size="lg"
          label={t("content_review.settings.published")}
          hint={t("content_review.settings.published_hint")}
          placeholder={t("content_review.settings.needs_state")}
          icon={publishedState ? <StateIcon state={publishedState} /> : undefined}
          value={publishedState?.id ?? null}
          onValueChange={(stateId) => {
            if (stateId) handleChange({ published: stateId });
          }}
          options={publishedOptions.map((state) => ({
            value: state.id,
            label: state.name,
            icon: <StateIcon state={state} />,
          }))}
          disabled={isSaving}
        />
        <PointsFields
          name="score_points"
          legend={t("content_review.settings.score_points")}
          hint={t("content_review.settings.score_points_hint")}
          error={errors.score_points}
          labels={SCORES.map(String)}
          getFieldName={(score) => t("content_review.settings.score_points_for", { score })}
          values={getPoints("score_points")}
          onChange={handlePointsChange("score_points")}
          disabled={isSaving}
        />
        <InputField
          size="lg"
          orientation="vertical"
          name="weekly_limit"
          label={t("content_review.settings.weekly_limit")}
          hint={t("content_review.settings.weekly_limit_hint")}
          error={errors.weekly_limit}
          inputMode="numeric"
          maxLength={3}
          value={weeklyLimit}
          onChange={(e) => {
            setErrors({});
            setWeeklyLimitText(e.target.value.trim());
          }}
          disabled={isSaving}
        />
        <PointsFields
          name="impression_points"
          legend={t("content_review.settings.impression_points")}
          hint={t("content_review.settings.impression_points_hint")}
          error={errors.impression_points}
          labels={getLevelLabels(IMPRESSION_LEVELS)}
          getFieldName={(level) => t("content_review.settings.impression_points_for", { level })}
          values={getPoints("impression_points")}
          onChange={handlePointsChange("impression_points")}
          disabled={isSaving}
        />
        <PointsFields
          name="engagement_points"
          legend={t("content_review.settings.engagement_points")}
          hint={t("content_review.settings.engagement_points_hint")}
          error={errors.engagement_points}
          labels={getLevelLabels(ENGAGEMENT_LEVELS)}
          getFieldName={(level) => t("content_review.settings.engagement_points_for", { level })}
          values={getPoints("engagement_points")}
          onChange={handlePointsChange("engagement_points")}
          disabled={isSaving}
        />
        <PointsFields
          name="lead_points"
          legend={t("content_review.settings.lead_points")}
          hint={t("content_review.settings.lead_points_hint")}
          error={errors.lead_points}
          labels={[t("content_review.settings.lead_booked"), t("content_review.settings.lead_held")]}
          getFieldName={(stage) => t("content_review.settings.lead_points_for", { stage })}
          values={getPoints("lead_points")}
          onChange={handlePointsChange("lead_points")}
          disabled={isSaving}
        />
        <SelectField<string>
          name="refresh_hour"
          size="lg"
          label={t("content_review.settings.refresh_hour")}
          hint={t("content_review.settings.refresh_hour_hint")}
          value={String(refreshHour)}
          onValueChange={(hour) => {
            if (hour) handleChange({ refresh_hour: Number(hour) });
          }}
          options={HOURS}
          disabled={isSaving}
        />
        <Button
          variant="primary"
          size="md"
          stretch="auto"
          label={t("save_changes")}
          onClick={handleSave}
          loading={isSaving}
        />
      </form>
      <LinkedInConnection result={linkedInResult} projectId={projectId} workspaceSlug={workspaceSlug} />
      <ZohoConnection projectId={projectId} workspaceSlug={workspaceSlug} />
    </div>
  );
});
