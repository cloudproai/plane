/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback } from "react";
import { useParams } from "next/navigation";
// hooks
import { EPageStoreType, usePageStore } from "@/hooks/store";
// store
import type { TPageInstance } from "@/store/pages/base-page";

/**
 * Archive and restore also change a page's sub-pages on the server (and restore can detach a page
 * from an archived parent), but the store only updates the page itself. This reloads the page list
 * when the page is part of a tree, so the sub-pages show their new state.
 */
export const useSyncPageTree = () => {
  const { workspaceSlug, projectId } = useParams();
  const { data, fetchPagesList } = usePageStore(EPageStoreType.PROJECT);

  return useCallback(
    async (page: TPageInstance) => {
      if (!workspaceSlug || !projectId || !page.id) return;
      const hasSubPages = Object.values(data).some((otherPage) => otherPage.parent === page.id);
      if (!hasSubPages && !page.parent) return;
      await fetchPagesList(workspaceSlug.toString(), projectId.toString()).catch(() => undefined);
    },
    [workspaceSlug, projectId, data, fetchPagesList]
  );
};
