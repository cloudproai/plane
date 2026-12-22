/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback } from "react";
import { useParams } from "next/navigation";
// plane imports
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
// services
import { ProjectPageService } from "@/services/page/project-page.service";
// store
import type { TPageInstance } from "@/store/pages/base-page";
// local imports
import { expandPageInTree } from "./expansion-store";

const projectPageService = new ProjectPageService();

/**
 * Who may move a page: its owner or a project admin (the server's rule, as for archive), who can
 * also edit it, while it is not locked or archived.
 */
export const canMovePage = (page: TPageInstance): boolean =>
  !!page.canCurrentUserEditPage && !!page.canCurrentUserArchivePage && !page.is_locked && !page.archived_at;

/**
 * Moves a page under another page, or to the top level when `parentId` is null.
 * Only `parent` is sent to the server, which also checks for loops. The tree updates at once and is
 * put back if the server refuses the move.
 */
export const useMovePage = () => {
  const { t } = useTranslation();
  const { workspaceSlug, projectId } = useParams();

  return useCallback(
    async (page: TPageInstance, parentId: string | null) => {
      const previousParentId = page.parent ?? null;
      if (!workspaceSlug || !projectId || !page.id || previousParentId === parentId) return;

      page.mutateProperties({ parent: parentId }, false);
      try {
        await projectPageService.update(workspaceSlug.toString(), projectId.toString(), page.id, { parent: parentId });
        if (parentId) expandPageInTree(parentId);
        setToast({
          type: "success",
          title: t("nested_pages.move.success.title"),
          message: parentId
            ? t("nested_pages.move.success.moved_under_page")
            : t("nested_pages.move.success.moved_to_top_level"),
        });
      } catch (error) {
        page.mutateProperties({ parent: previousParentId }, false);
        setToast({
          type: "error",
          title: t("toast.error"),
          message: (error as { error?: string } | undefined)?.error || t("nested_pages.move.error_message"),
        });
      }
    },
    [workspaceSlug, projectId, t]
  );
};
