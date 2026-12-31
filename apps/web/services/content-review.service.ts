/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { API_BASE_URL } from "@plane/constants";
import { generateFileUploadPayload } from "@plane/services";
import type { TFileSignedURLResponse, TIssuePriorities, TPaginationInfo } from "@plane/types";
// services
import { APIService } from "@/services/api.service";
import { FileUploadService } from "@/services/file-upload.service";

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

export type TPostAttachment = "" | "images" | "video" | "document" | "link";

/** A file that was checked against LinkedIn's rules. */
export type TPostFile = {
  asset_id: string;
  name: string;
  type: string;
  size: number;
  width: number | null;
  height: number | null;
  /** Of a video. */
  seconds: number | null;
  /** Of a document, when its format says so. */
  pages: number | null;
  /** For people who cannot see the image. For a document it is the title. */
  alt_text: string;
};

/** What the writer can change in a post. */
export type TPostContent = {
  text: string;
  attachment: TPostAttachment;
  files: TPostFile[];
  link_url: string;
  link_title: string;
  link_description: string;
};

/** Changes with everything in the post. An approval is for one version only. */
export type TPostWithVersion = TPostContent & { version: string };

export type TPublicationStatus = "queued" | "uploading" | "posting" | "published" | "failed" | "unsure";

export type TPostDraft = TPostWithVersion & {
  /** Why the post cannot be changed any more. */
  lock: "publishing" | "published" | null;
  /** What it still needs before a review. */
  problem: string | null;
  is_approved: boolean;
  is_changed_since_approval: boolean;
  /** Whether the current user may publish. */
  can_publish: boolean;
  /** Why it cannot be published now. Only for people who may publish. */
  publish_problem: string | null;
  pages: { id: string; name: string }[];
  publication: {
    status: TPublicationStatus;
    error_code: string;
    /** In LinkedIn's own words. */
    error_message: string;
    page_name: string;
    link: string;
    /** Whether the work item was moved and connected to its post too. */
    is_finished: boolean;
  } | null;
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
  /** The LinkedIn post from the editor. */
  post: TPostWithVersion | null;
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
  /** The version of the LinkedIn post that the reviewer saw. */
  post_version: string;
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
  /** The state of work that is on LinkedIn. */
  published: string | null;
  /** The points a post earns for each review score, from 1 to 10. */
  score_points: number[];
  /** How many posts of one writer earn points in a week. */
  weekly_limit: number;
  /** The points for each level of impressions and of engagement. The first number is for posts below the first level. */
  impression_points: number[];
  engagement_points: number[];
  /** The points of a lead with a booked call, and with a held one. */
  lead_points: number[];
  /** When the leaderboard gets its new numbers each day, as a full hour in Nepal. */
  refresh_hour: number;
};

export type TReviewSettingsPayload = TReviewStepStates &
  Pick<
    TReviewSettings,
    | "reviewer_ids"
    | "min_approval_score"
    | "approval_state_ids"
    | "admins_can_skip_review"
    | "score_points"
    | "weekly_limit"
    | "impression_points"
    | "engagement_points"
    | "lead_points"
    | "refresh_hour"
  > & { published?: string };

/** What the leaderboard needs to know about a work item. */
export type TContentPostStatus = {
  /** Whether its latest review approved it. */
  is_approved: boolean;
  /** Whether Plane looks for posts that were published by hand. */
  finds_posts: boolean;
  post: {
    id: string;
    writer_id: string | null;
    link: string;
    score: number;
    points: number;
    published_at: string;
    /** Whether Plane found the post on a page, which it needs for the numbers. */
    is_connected: boolean;
  } | null;
};

/** A post that Plane found on one of the LinkedIn pages. */
export type TPagePost = {
  id: string;
  text: string;
  link: string;
  page_name: string;
  published_at: string;
};

export type TLinkedInAccount = {
  id: string;
  client_id: string;
  has_secret: boolean;
  is_connected: boolean;
  expires_at: string | null;
  expires_soon: boolean;
  last_synced_at: string | null;
  last_error: string;
  pages: { id: string; name: string; is_active: boolean }[];
};

export type TConnections = {
  linkedin: {
    redirect_uri: string;
    /** Usually one. The company's pages can also belong to different LinkedIn accounts. */
    accounts: TLinkedInAccount[];
    unconnected_posts: TPagePost[];
  };
  zoho: {
    region: string;
    client_id: string;
    is_connected: boolean;
    last_synced_at: string | null;
    last_error: string;
    unassigned_leads: { id: string; company: string; sourced_by: string; stage: TLeadStage }[];
  };
};

export type TLeadStage = "booked" | "held";

export type TLeaderboardCategory = "content" | "impressions" | "engagement" | "leads";

export type TLeaderboardPost = {
  /** These three are `null` for guests who may not see the work item. */
  issue_id: string | null;
  issue_name: string | null;
  issue_sequence_id: number | null;
  link: string;
  score: number;
  published_at: string;
  points: number;
  /** It earned nothing because the writer had enough posts that week. */
  is_over_limit: boolean;
  /** `null` while there are no numbers from LinkedIn. */
  impression_points: number | null;
  engagement_points: number | null;
  /** The numbers of the first day are provisional, the ones of day 7 are final. */
  numbers_status: "not_connected" | "not_measured" | "waiting" | "provisional" | "final";
  /** They were read later than for other posts. */
  numbers_late: boolean;
  /** Deleted after a while. The points stay. */
  counts: { impressions: number; likes: number; comments: number; shares: number } | null;
};

export type TLeaderboardLead = {
  id: string;
  /** Empty for guests. */
  company: string;
  stage: TLeadStage;
  points: number;
  created_at: string;
};

export type TLeaderboardRow = {
  rank: number;
  user_id: string;
  /** `null` while a category is not measured. */
  points: Record<TLeaderboardCategory, number | null>;
  total: number;
  /** `null` for people who only have leads. */
  average_score: number | null;
  posts: TLeaderboardPost[];
  leads: TLeaderboardLead[];
};

export type TLeaderboard = {
  rows: TLeaderboardRow[];
  /** Published work that earns points once its LinkedIn post is linked. */
  posts_to_link: { issue_id: string; issue_name: string; issue_sequence_id: number; writer_ids: string[] }[];
};

export type TReviewHistoryPage = TPaginationInfo & { results: TContentReview[] };

export class ContentReviewService extends APIService {
  private fileUploadService = new FileUploadService();

  constructor() {
    super(API_BASE_URL);
  }

  private async send<T>(
    method: "get" | "post" | "put" | "patch" | "delete",
    workspaceSlug: string,
    projectId: string,
    path: string,
    data?: object
  ): Promise<T> {
    const url = `/api/workspaces/${workspaceSlug}/projects/${projectId}/${path}`;
    return (data ? this[method](url, data) : this[method](url))
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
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

  async fetchLeaderboard(workspaceSlug: string, projectId: string): Promise<TLeaderboard> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/content-reviews/leaderboard/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async fetchPost(workspaceSlug: string, projectId: string, issueId: string): Promise<TContentPostStatus> {
    return this.get(`/api/workspaces/${workspaceSlug}/projects/${projectId}/issues/${issueId}/content-post/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  /** Link the work item to its LinkedIn post, by a pasted link or as one that Plane found. */
  async savePost(
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    data: { link: string } | { page_post_id: string }
  ): Promise<TContentPostStatus> {
    return this.put(`/api/workspaces/${workspaceSlug}/projects/${projectId}/issues/${issueId}/content-post/`, data)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  async removePost(workspaceSlug: string, projectId: string, issueId: string): Promise<TContentPostStatus> {
    return this.delete(`/api/workspaces/${workspaceSlug}/projects/${projectId}/issues/${issueId}/content-post/`)
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }
  /** The posts on the pages that could be the one of this work item. */
  async fetchPostChoices(workspaceSlug: string, projectId: string, issueId: string): Promise<TPagePost[]> {
    return this.send("get", workspaceSlug, projectId, `issues/${issueId}/content-post/choices/`);
  }

  async fetchPostDraft(workspaceSlug: string, projectId: string, issueId: string): Promise<TPostDraft> {
    return this.send("get", workspaceSlug, projectId, `issues/${issueId}/post-draft/`);
  }

  /** `baseVersion` is the version the changes were made to. The API refuses them when there is another one by now. */
  async savePostDraft(
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    content: TPostContent,
    baseVersion: string
  ): Promise<TPostDraft> {
    return this.send("put", workspaceSlug, projectId, `issues/${issueId}/post-draft/`, {
      ...content,
      files: content.files.map(({ asset_id, alt_text }) => ({ asset_id, alt_text })),
      base_version: baseVersion,
    });
  }

  /** Upload a file, then let the API check whether LinkedIn would take it. */
  async uploadPostFile(
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    data: { attachment: TPostAttachment; file: File; type: string; onProgress: (percent: number) => void }
  ): Promise<TPostFile> {
    const { attachment, file, type, onProgress } = data;
    const path = `issues/${issueId}/post-draft/files/`;
    const upload = await this.send<TFileSignedURLResponse>("post", workspaceSlug, projectId, path, {
      attachment,
      name: file.name,
      type,
      size: file.size,
    });
    await this.fileUploadService.uploadFile(
      upload.upload_data.url,
      generateFileUploadPayload(upload, file),
      ({ progress }) => onProgress(Math.round((progress ?? 0) * 100))
    );
    const checked = await this.send<Omit<TPostFile, "alt_text">>(
      "patch",
      workspaceSlug,
      projectId,
      `${path}${upload.asset_id}/`,
      {}
    );
    return { ...checked, alt_text: "" };
  }

  async readLink(
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    url: string
  ): Promise<{ title: string; description: string; file: Omit<TPostFile, "alt_text"> | null }> {
    return this.send("post", workspaceSlug, projectId, `issues/${issueId}/post-draft/link/`, { url });
  }

  async publishPost(
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    data: { page_id: string; version: string }
  ): Promise<TPostDraft> {
    return this.send("post", workspaceSlug, projectId, `issues/${issueId}/post-draft/publication/`, data);
  }

  /** LinkedIn did not say whether it published the post, so someone looked at the page. */
  async resolvePublication(
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    isOnPage: boolean
  ): Promise<TPostDraft> {
    return this.send("patch", workspaceSlug, projectId, `issues/${issueId}/post-draft/publication/`, {
      is_on_page: isOnPage,
    });
  }

  async fetchConnections(workspaceSlug: string, projectId: string): Promise<TConnections> {
    return this.send("get", workspaceSlug, projectId, "content-reviews/connections/");
  }

  /** Look for new posts, numbers and leads now. It runs in the background. */
  async syncConnections(workspaceSlug: string, projectId: string): Promise<void> {
    return this.send("post", workspaceSlug, projectId, "content-reviews/connections/sync/");
  }

  /** Someone still has to sign in with the new account. Without a secret, it uses the one of the same app. */
  async addLinkedInAccount(
    workspaceSlug: string,
    projectId: string,
    data: { client_id: string; client_secret: string }
  ): Promise<TConnections> {
    return this.send("post", workspaceSlug, projectId, "content-reviews/linkedin/", data);
  }

  async updateLinkedInAccount(
    workspaceSlug: string,
    projectId: string,
    accountId: string,
    data: { client_id: string; client_secret: string } | { active_page_ids: string[] }
  ): Promise<TConnections> {
    return this.send("put", workspaceSlug, projectId, `content-reviews/linkedin/${accountId}/`, data);
  }

  async disconnectLinkedInAccount(workspaceSlug: string, projectId: string, accountId: string): Promise<TConnections> {
    return this.send("delete", workspaceSlug, projectId, `content-reviews/linkedin/${accountId}/`);
  }

  /** The address on LinkedIn where a page admin gives Plane access. */
  async startLinkedInSignIn(workspaceSlug: string, projectId: string, accountId: string): Promise<{ url: string }> {
    return this.send("post", workspaceSlug, projectId, `content-reviews/linkedin/${accountId}/sign-in/`);
  }

  async connectZoho(
    workspaceSlug: string,
    projectId: string,
    data: { region: string; client_id: string; client_secret: string; code: string }
  ): Promise<TConnections> {
    return this.send("put", workspaceSlug, projectId, "content-reviews/zoho/", data);
  }

  async disconnectZoho(workspaceSlug: string, projectId: string): Promise<TConnections> {
    return this.send("delete", workspaceSlug, projectId, "content-reviews/zoho/");
  }

  /** Say who sourced a lead. */
  async assignLead(workspaceSlug: string, projectId: string, leadId: string, userId: string): Promise<TConnections> {
    return this.send("patch", workspaceSlug, projectId, `content-reviews/leads/${leadId}/`, { user_id: userId });
  }
}
