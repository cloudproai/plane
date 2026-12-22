/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { SendOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
// components
import type { TIssueOperations } from "@/components/issues/issue-detail";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useProjectState } from "@/hooks/store/use-project-state";
// services
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { useReviewSettings } from "./use-review-settings";

const contentReviewService = new ContentReviewService();

type Props = {
  disabled: boolean;
  issueId: string;
  issueOperations: TIssueOperations;
  projectId: string;
  workspaceSlug: string;
};

/** Hands a draft over to the reviewers. Only for work that is planned, in progress or sent back, in projects with reviews. */
export const SendForReviewButton = observer(function SendForReviewButton(props: Props) {
  const { disabled, issueId, issueOperations, projectId, workspaceSlug } = props;
  // states
  const [isSending, setIsSending] = useState(false);
  // hooks
  const { t } = useTranslation();
  const {
    issue: { getIssueById },
  } = useIssueDetail();
  const { getStateById } = useProjectState();
  const { states: reviewStates } = useReviewSettings(workspaceSlug, projectId);
  // derived values
  const state = getStateById(getIssueById(issueId)?.state_id);

  if (disabled || !reviewStates || !state) return null;
  if (state.id === reviewStates.inReview.id || state.id === reviewStates.readyToPublish.id) return null;
  const isPlannedOrStarted = state.group === "unstarted" || state.group === "started";
  if (!isPlannedOrStarted && state.id !== reviewStates.changesRequested.id) return null;

  const handleSend = async () => {
    setIsSending(true);
    try {
      const { state_id } = await contentReviewService.sendForReview(workspaceSlug, projectId, issueId);
      // the server has already moved it; this moves the card in the list behind and reloads the activity
      await issueOperations.update(workspaceSlug, projectId, issueId, { state_id });
      setToast({ type: "success", title: t("common.success"), message: t("content_review.send.success") });
    } catch (error) {
      const code = (error as { code?: string } | undefined)?.code;
      const isDraftProblem = code === "no_draft" || code === "draft_private";
      setToast({
        type: "error",
        title: t("common.error.label"),
        message: t(isDraftProblem ? `content_review.send.${code}` : "content_review.send.error"),
      });
      // someone else may have moved it in the meantime
      if (!isDraftProblem) await issueOperations.fetch(workspaceSlug, projectId, issueId);
    } finally {
      setIsSending(false);
    }
  };

  return (
    <div>
      <Button
        variant="secondary"
        size="sm"
        stretch="auto"
        icon={<Icon icon={SendOutline} />}
        label={t("content_review.send.button")}
        onClick={handleSend}
        loading={isSending}
      />
    </div>
  );
});
