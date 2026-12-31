/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import useSWR from "swr";
// services
import type { TLinkedInAccount } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";

const contentReviewService = new ContentReviewService();

/** The connections to LinkedIn and Zoho. Only project admins may see them. */
export const useConnections = (workspaceSlug: string, projectId: string) =>
  useSWR(["CONTENT_REVIEW_CONNECTIONS", workspaceSlug, projectId], ([, slug, project]: [string, string, string]) =>
    contentReviewService.fetchConnections(slug, project)
  );

/** What people know a LinkedIn account by: the pages that the project uses, or else all that it manages. */
export const getPageNames = ({ pages }: TLinkedInAccount) => {
  const used = pages.filter((page) => page.is_active);
  return (used.length > 0 ? used : pages).map(({ name }) => name).join(", ");
};
