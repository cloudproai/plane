/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { API_BASE_URL } from "@plane/constants";
import type { TIssuePriorities, TPaginationInfo } from "@plane/types";
// services
import { APIService } from "@/services/api.service";

export type TReviewDecision = "approved" | "changes_requested";

export type TContentReview = {
  id: string;
  issue_id: string;
  issue_name: string;
  issue_sequence_id: number;
  reviewer_id: string | null;
  writer_ids: string[];
  page_ids: string[];
  score: number;
  /** The reviewer only checked changes in approved work. The score is still the one of the approval. */
  is_check: boolean;
  decision: TReviewDecision;
  feedback: string;
  /** 1 for a work item's first review, 2 for the next one, and so on. */
  round: number;
  created_at: string;
};

export type TReviewDraft = {
  page_id: string;
  title: string;
  status: "available" | "private" | "unavailable";
};

export type TReviewQueueItem = {
  id: string;
  name: string;
  sequence_id: number;
  priority: TIssuePriorities | null;
  target_date: string | null;
  in_review_since: string;
  drafts: TReviewDraft[];
  external_links: { url: string; title: string }[];
  writer_ids: string[];
  past_reviews: TContentReview[];
  /** Set when the work was approved before. Then only its changes need a look, and it keeps this score. */
  kept_score: number | null;
};

export type TReviewTotals = {
  reviews: number;
  average_score: number | null;
  approved: number;
  changes_requested: number;
};

export type TReviewSummary = TReviewTotals & {
  reviews_to_approval: number | null;
  writers: (TReviewTotals & { user_id: string; reviews_to_approval: number | null })[];
  reviewers: (TReviewTotals & { user_id: string })[];
};

export type TReviewPayload = {
  /** Left out for a check of the changes in approved work, which keeps its score. */
  score?: number;
  decision: TReviewDecision;
  feedback: string;
};

export type TReviewStep = "in_review" | "ready_to_publish" | "changes_requested";

/** The id of the state each review step uses. */
export type TReviewStepStates = Record<TReviewStep, string>;

export type TReviewSettings = Record<TReviewStep, string | null> & {
  /** Whether an admin chose the states. Until then the API finds them by name. */
  is_saved: boolean;
  /** The only people who may score drafts. Empty while the project's admins do. */
  reviewer_ids: string[];
  /** Whether the current user may score drafts. */
  can_review: boolean;
  /** The lowest score a draft can be approved with. */
  min_approval_score: number;
  /** The states only approved work can move to. Empty when work can move anywhere. */
  approval_state_ids: string[];
  /** Whether project admins can move work to those states without a review. */
  admins_can_skip_review: boolean;
};

export type TReviewSettingsPayload = TReviewStepStates &
  Pick<TReviewSettings, "reviewer_ids" | "min_approval_score" | "approval_state_ids" | "admins_can_skip_review">;

export type TReviewHistoryPage = TPaginationInfo & { results: TContentReview[] };

export class ContentReviewService extends APIService {
  constructor() {
    super(API_BASE_URL);
  }

  async fetchQueue(workspaceSlug: string, projectId: string): Promise<TReviewQueueItem[]> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/content-reviews/queue/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async fetchHistory(workspaceSlug: string, projectId: string, cursor?: string): Promise<TReviewHistoryPage> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/content-reviews/`, {
      params: cursor ? { cursor } : {},
    })
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async fetchSummary(workspaceSlug: string, projectId: string): Promise<TReviewSummary> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/content-reviews/summary/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async fetchSettings(workspaceSlug: string, projectId: string): Promise<TReviewSettings> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/content-reviews/settings/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async updateSettings(
    workspaceSlug: string,
    projectId: string,
    data: TReviewSettingsPayload
  ): Promise<TReviewSettings> {
    return this.put(`/api/workspaces/${workspaceSlug}/projects/${projectId}/content-reviews/settings/`, data)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async submit(
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    data: TReviewPayload
  ): Promise<TContentReview & { state_name: string }> {
    return this.post(`/api/workspaces/${workspaceSlug}/projects/${projectId}/issues/${issueId}/content-review/`, data)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async sendForReview(
    workspaceSlug: string,
    projectId: string,
    issueId: string
  ): Promise<{ id: string; state_id: string }> {
    return this.post(`/api/workspaces/${workspaceSlug}/projects/${projectId}/issues/${issueId}/send-for-review/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }
}
