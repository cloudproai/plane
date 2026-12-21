/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// types
import type { TPageNavigationTabs } from "@plane/types";
// components
import { ListLayout } from "@/components/core/list";
import { hasActivePageFilters } from "@/components/pages/nested/helpers";
import { PagesTreeList } from "@/components/pages/nested/tree-list";
// plane web hooks
import type { EPageStoreType } from "@/hooks/store";
import { usePageStore } from "@/hooks/store";
// local imports
import { PageListBlock } from "./block";

type TPagesListRoot = {
  pageType: TPageNavigationTabs;
  storeType: EPageStoreType;
};

export const PagesListRoot = observer(function PagesListRoot(props: TPagesListRoot) {
  const { pageType, storeType } = props;
  // store hooks
  const { getCurrentProjectFilteredPageIdsByTab, filters } = usePageStore(storeType);
  // derived values
  const filteredPageIds = getCurrentProjectFilteredPageIdsByTab(pageType);
  // nested pages: show the page tree unless a search or filter is applied
  const isSearchingOrFiltering = filters.searchQuery.trim() !== "" || hasActivePageFilters(filters.filters);

  if (!filteredPageIds) return <></>;
  if (!isSearchingOrFiltering)
    return (
      <PagesTreeList pageIds={filteredPageIds} storeType={storeType} isDragAndDropEnabled={pageType !== "archived"} />
    );
  return (
    <ListLayout>
      {filteredPageIds.map((pageId) => (
        <PageListBlock key={pageId} pageId={pageId} storeType={storeType} />
      ))}
    </ListLayout>
  );
});
