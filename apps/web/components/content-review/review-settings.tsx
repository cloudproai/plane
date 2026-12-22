/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { SelectField } from "@makeplane/propel/components/select-field";
import { StateGroupIcon } from "@plane/blocks/icons";
import { setToast } from "@plane/blocks/toast";
import { EIconSize } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import type { IState, TStateGroups } from "@plane/types";
// hooks
import { useProjectState } from "@/hooks/store/use-project-state";
// services
import type { TReviewStep, TReviewStepStates } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";
// local imports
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

/** Lets a project admin choose which state each review step uses. */
export const ReviewSettings = observer(function ReviewSettings(props: Props) {
  const { projectId, workspaceSlug } = props;
  // states
  const [changes, setChanges] = useState<Partial<TReviewStepStates>>({});
  const [errors, setErrors] = useState<Partial<Record<TReviewStep, string>>>({});
  const [isSaving, setIsSaving] = useState(false);
  // hooks
  const { t } = useTranslation();
  const { getProjectStates } = useProjectState();
  const { settings, mutate } = useReviewSettings(workspaceSlug, projectId);
  // derived values
  const projectStates = getProjectStates(projectId) ?? [];
  const fields = REVIEW_STEPS.map(({ step, groups }) => {
    const options = projectStates.filter(({ group }) => groups.includes(group));
    const stateId = changes[step] ?? settings?.[step];
    return { step, options, selected: options.find(({ id }) => id === stateId) };
  });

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
      const stateIds = Object.fromEntries(
        fields.map(({ step, selected }) => [step, selected?.id])
      ) as TReviewStepStates;
      const saved = await contentReviewService.updateSettings(workspaceSlug, projectId, stateIds);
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
              if (!stateId) return;
              setErrors({});
              setChanges((current) => ({ ...current, [step]: stateId }));
            }}
            options={options.map((state) => ({
              value: state.id,
              label: state.name,
              icon: <StateIcon state={state} />,
            }))}
            disabled={isSaving}
          />
        ))}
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
