/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useMemo } from "react";
import { useParams } from "next/navigation";
import { AddOutline } from "@makeplane/propel/icons";
// plane imports
import type { TContextMenuItem } from "@plane/blocks/context-menu";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
// components
import type { TPageActions } from "@/components/pages/dropdowns/actions";
// hooks
import type { EPageStoreType } from "@/hooks/store";
import { usePageStore } from "@/hooks/store";
import { useAppRouter } from "@/hooks/use-app-router";
// store
import type { TPageInstance } from "@/store/pages/base-page";
// local imports
import { expandPageInTree } from "./expansion-store";

type Props = {
  page: TPageInstance;
  storeType: EPageStoreType;
};

/**
 * "Add sub-page" menu option: creates a page under `page` with the same access (public/private)
 * and opens it.
 */
export const useAddSubPageOption = (props: Props): TContextMenuItem & { key: TPageActions } => {
  const { page, storeType } = props;
  // plane hooks
  const { t } = useTranslation();
  // router
  const router = useAppRouter();
  const { workspaceSlug, projectId } = useParams();
  // store hooks
  const { canCurrentUserCreatePage, createPage } = usePageStore(storeType);
  // derived values
  const { id: pageId, access, archived_at } = page;

  const handleAddSubPage = useCallback(async () => {
    if (!pageId) return;
    try {
      const subPage = await createPage({ parent: pageId, access });
      expandPageInTree(pageId);
      if (subPage?.id) router.push(`/${workspaceSlug}/projects/${projectId}/pages/${subPage.id}`);
    } catch (error) {
      setToast({
        type: "error",
        title: t("toast.error"),
        message: (error as { error?: string } | undefined)?.error || t("nested_pages.create.error_message"),
      });
    }
  }, [pageId, access, createPage, router, workspaceSlug, projectId, t]);

  return useMemo(
    () => ({
      key: "add-sub-page",
      action: handleAddSubPage,
      title: t("nested_pages.create.menu_label"),
      icon: AddOutline,
      shouldRender: canCurrentUserCreatePage && !archived_at,
    }),
    [handleAddSubPage, canCurrentUserCreatePage, archived_at, t]
  );
};
