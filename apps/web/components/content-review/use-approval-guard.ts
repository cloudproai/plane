/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback } from "react";
import { useParams } from "next/navigation";
// plane imports
import { setToast } from "@plane/blocks/toast";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
// hooks
import { useProjectState } from "@/hooks/store/use-project-state";
import { useUserPermissions } from "@/hooks/store/user";
// local imports
import { useSettingsRequest } from "./use-review-settings";

// Every state picker in a list uses the guard, so the settings are only fetched when they are not there yet
const FETCH_ONCE = {
  revalidateIfStale: false,
  revalidateOnFocus: false,
  revalidateOnMount: undefined,
  revalidateOnReconnect: false,
};

/** Whether the API refused to move approved work, because its LinkedIn post changed after the approval. */
export const isChangedAfterApproval = (error: unknown): boolean =>
  [(error as { code?: string | string[] } | undefined)?.code].flat().includes("changed_after_approval");

/**
 * In the review settings, a project admin chooses the states that only approved work can move to. Returns a
 * function that says whether the current user may not choose a state, and tells them why. The API enforces the
 * same rule, so nothing is stopped here while the settings are loading. Call it from an observer.
 */
export const useApprovalGuard = (projectId: string | null | undefined) => {
  const { workspaceSlug: routerSlug } = useParams();
  const workspaceSlug = routerSlug?.toString() ?? "";
  // hooks
  const { t } = useTranslation();
  const { getStateById } = useProjectState();
  const { allowPermissions } = useUserPermissions();
  const isAdmin =
    !!projectId && allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.PROJECT, workspaceSlug, projectId);
  // guests cannot change the state of work items anyway
  const canMoveWork =
    isAdmin ||
    (!!projectId &&
      allowPermissions([EUserPermissions.MEMBER], EUserPermissionsLevel.PROJECT, workspaceSlug, projectId));
  const { data: settings } = useSettingsRequest(workspaceSlug, canMoveWork ? projectId : undefined, FETCH_ONCE);
  // while a step has no state nobody can review, so nothing is guarded either
  const isSetUp = !!settings?.in_review && !!settings.ready_to_publish && !!settings.changes_requested;
  const isExempt = isAdmin && !!settings?.admins_can_skip_review;
  const guardedStateIds = isSetUp && !isExempt ? settings.approval_state_ids : undefined;

  return useCallback(
    (stateId: string | null | undefined, currentStateId?: string | null): boolean => {
      if (!stateId || !guardedStateIds?.includes(stateId)) return false;
      // work that is already in one of these states was approved, so it can move on to the others
      if (currentStateId && guardedStateIds.includes(currentStateId)) return false;
      setToast({
        type: "warning",
        title: t("content_review.needs_approval.title"),
        message: t("content_review.needs_approval.message", { state: getStateById(stateId)?.name ?? "" }),
      });
      return true;
    },
    [guardedStateIds, getStateById, t]
  );
};
