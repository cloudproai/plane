/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import useSWR from "swr";
import type { SWRConfiguration } from "swr";
// plane imports
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import type { IState } from "@plane/types";
// hooks
import { useProjectState } from "@/hooks/store/use-project-state";
import { useUserPermissions } from "@/hooks/store/user";
// services
import { ContentReviewService } from "@/services/content-review.service";
import type { TReviewSettings } from "@/services/content-review.service";

const contentReviewService = new ContentReviewService();

export type TReviewStates = {
  inReview: IState;
  readyToPublish: IState;
  changesRequested: IState;
};

export const useSettingsRequest = (
  workspaceSlug: string,
  projectId: string | undefined,
  config?: SWRConfiguration<TReviewSettings>
) =>
  useSWR(
    projectId ? ["CONTENT_REVIEW_SETTINGS", workspaceSlug, projectId] : null,
    ([, slug, project]: [string, string, string]) => contentReviewService.fetchSettings(slug, project),
    config
  );

/**
 * Which states the project's reviews use, and who reviews. The API works the states out: the ones an admin
 * chose, or else the ones with the default names. `states` is `undefined` while a review step has no state,
 * and while loading. Call it from an observer, so that it follows the state store.
 */
export const useReviewSettings = (workspaceSlug: string, projectId: string) => {
  const { getStateById } = useProjectState();
  const { allowPermissions } = useUserPermissions();
  const { data: settings, error, mutate } = useSettingsRequest(workspaceSlug, projectId);

  const isAdmin = allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.PROJECT, workspaceSlug, projectId);
  const inReview = getStateById(settings?.in_review);
  const readyToPublish = getStateById(settings?.ready_to_publish);
  const changesRequested = getStateById(settings?.changes_requested);
  const states: TReviewStates | undefined =
    inReview && readyToPublish && changesRequested ? { inReview, readyToPublish, changesRequested } : undefined;

  return { settings, states, isAdmin, error, mutate };
};

/**
 * Whether the project menu shows the review page: for admins and reviewers, once the project uses reviews. It
 * stays when a chosen state was deleted, because the page is where an admin finds out and picks another one.
 */
export const useHasReviewPage = (workspaceSlug: string, projectId: string): boolean => {
  const { allowPermissions } = useUserPermissions();
  const isAdmin = allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.PROJECT, workspaceSlug, projectId);
  const isMember = allowPermissions([EUserPermissions.MEMBER], EUserPermissionsLevel.PROJECT, workspaceSlug, projectId);
  const { data: settings } = useSettingsRequest(workspaceSlug, isAdmin || isMember ? projectId : undefined);

  if (!settings || !(isAdmin || settings.can_review)) return false;
  return settings.is_saved || !!(settings.in_review && settings.ready_to_publish && settings.changes_requested);
};
