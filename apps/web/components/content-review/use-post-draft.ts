/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import useSWR from "swr";
// services
import { ContentReviewService } from "@/services/content-review.service";
import type { TPostDraft } from "@/services/content-review.service";

const contentReviewService = new ContentReviewService();

/** Whether Plane is still sending the post to LinkedIn, or still moving the work item afterwards. */
export const isPublishing = (draft: TPostDraft | undefined): boolean => {
  const { status, is_finished: isFinished } = draft?.publication ?? {};
  return (
    status === "queued" || status === "uploading" || status === "posting" || (status === "published" && !isFinished)
  );
};

/** The LinkedIn post of a work item. Everything that uses it shares one request. */
export const usePostDraft = (
  workspaceSlug: string,
  projectId: string,
  issueId: string,
  /** What can be done with the post depends on the state, so another state loads it again. */
  stateId: string | null | undefined
) =>
  useSWR(
    stateId ? ["CONTENT_POST_DRAFT", workspaceSlug, projectId, issueId, stateId] : null,
    ([, slug, project, issue]: [string, string, string, string, string]) =>
      contentReviewService.fetchPostDraft(slug, project, issue),
    { keepPreviousData: true, refreshInterval: (draft) => (isPublishing(draft) ? 4000 : 0) }
  );
