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
import { SCORES } from "./review-form";
import { useReviewSettings } from "./use-review-settings";

const contentReviewService = new ContentReviewService();

// the API refuses the other groups too: only approved work can be finished
const OPEN_GROUPS: TStateGroups[] = ["backlog", "unstarted", "started"];
const REVIEW_STEPS: { step: TReviewStep; groups: TStateGroups[] }[] = [
  { step: "in_review", groups: OPEN_GROUPS },
  { step: "ready_to_publish", groups: [...OPEN_GROUPS, "completed"] },
  { step: "changes_requested", groups: OPEN_GROUPS },
];

function StateIcon({ state }: { state: IState }) {
  return <StateGroupIcon stateGroup={state.group} color={state.color} size={EIconSize.LG} />;
}

type Props = {
  projectId: string;
  workspaceSlug: string;
};

/** Lets a project admin choose who reviews, which states reviews use, and what needs an approval. */
export const ReviewSettings = observer(function ReviewSettings(props: Props) {
  const { projectId, workspaceSlug } = props;
  // states
  const [changes, setChanges] = useState<Partial<TReviewSettingsPayload>>({});
  const [errors, setErrors] = useState<Partial<Record<TReviewStep, string>>>({});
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

  const handleChange = (change: Partial<TReviewSettingsPayload>) => {
    setErrors({});
    setChanges((current) => ({ ...current, ...change }));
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
      });
      await mutate(saved, { revalidate: false });
      setChanges({});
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
    <div className="size-full overflow-y-auto">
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
        <Button
          variant="primary"
          size="md"
          stretch="auto"
          label={t("save_changes")}
          onClick={handleSave}
          loading={isSaving}
        />
      </form>
    </div>
  );
});
