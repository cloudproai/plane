/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useRef } from "react";
import { observer } from "mobx-react";
import { Logo } from "@plane/blocks/emoji-icon-picker";
import { ChevronRightOutline, PagesOutline } from "@makeplane/propel/icons";
// plane imports
import { useTranslation } from "@plane/i18n";
import { cn, getPageName } from "@plane/utils";
// components
import { ListItem, ListLayout } from "@/components/core/list";
import { BlockItemAction } from "@/components/pages/list/block-item-action";
// hooks
import type { EPageStoreType } from "@/hooks/store";
import { usePage, usePageStore } from "@/hooks/store";
import { usePlatformOS } from "@/hooks/use-platform-os";
// local imports
import { expandedPageIds, togglePageInTree } from "./expansion-store";
import type { TPageTree } from "./helpers";
import { buildPageTree } from "./helpers";
import { TopLevelDropZone, usePageRowDnd } from "./tree-dnd";

const INDENT_PER_LEVEL_PX = 24;

type TPagesTreeListProps = {
  /** the pages of the current tab, already sorted */
  pageIds: string[];
  storeType: EPageStoreType;
  /** drag a page onto another page to move it there (off on the archived tab) */
  isDragAndDropEnabled: boolean;
};

/** Page list shown as a tree: top-level pages with expandable sub-pages. */
export const PagesTreeList = observer(function PagesTreeList(props: TPagesTreeListProps) {
  const { pageIds, storeType, isDragAndDropEnabled } = props;
  // store hooks
  const { getPageById } = usePageStore(storeType);
  // derived values
  const tree = buildPageTree(pageIds, (pageId) => getPageById(pageId)?.parent);

  return (
    <ListLayout>
      {tree.rootIds.map((pageId) => (
        <PageTreeNode
          key={pageId}
          pageId={pageId}
          depth={0}
          pathIds={[]}
          tree={tree}
          storeType={storeType}
          isDragAndDropEnabled={isDragAndDropEnabled}
        />
      ))}
      {isDragAndDropEnabled && <TopLevelDropZone storeType={storeType} />}
    </ListLayout>
  );
});

type TPageTreeNodeProps = {
  pageId: string;
  depth: number;
  /** ids of the pages above this one, to stop at a parent loop */
  pathIds: string[];
  tree: TPageTree;
  storeType: EPageStoreType;
  isDragAndDropEnabled: boolean;
};

const PageTreeNode = observer(function PageTreeNode(props: TPageTreeNodeProps) {
  const { pageId, depth, pathIds, tree, storeType, isDragAndDropEnabled } = props;
  // derived values
  const childIds = (tree.childIdsByParent[pageId] ?? []).filter((childId) => !pathIds.includes(childId));
  const isExpanded = childIds.length > 0 && expandedPageIds.has(pageId);
  const childPathIds = [...pathIds, pageId];

  return (
    <>
      <PageTreeBlock
        pageId={pageId}
        depth={depth}
        subPageCount={childIds.length}
        isExpanded={isExpanded}
        storeType={storeType}
        isDragAndDropEnabled={isDragAndDropEnabled}
      />
      {isExpanded &&
        childIds.map((childId) => (
          <PageTreeNode
            key={childId}
            pageId={childId}
            depth={depth + 1}
            pathIds={childPathIds}
            tree={tree}
            storeType={storeType}
            isDragAndDropEnabled={isDragAndDropEnabled}
          />
        ))}
    </>
  );
});

type TPageTreeBlockProps = {
  pageId: string;
  depth: number;
  subPageCount: number;
  isExpanded: boolean;
  storeType: EPageStoreType;
  isDragAndDropEnabled: boolean;
};

const PageTreeBlock = observer(function PageTreeBlock(props: TPageTreeBlockProps) {
  const { pageId, depth, subPageCount, isExpanded, storeType, isDragAndDropEnabled } = props;
  // plane hooks
  const { t } = useTranslation();
  // refs
  const parentRef = useRef<HTMLDivElement>(null);
  const rowRef = useRef<HTMLDivElement>(null);
  // hooks
  const page = usePage({
    pageId,
    storeType,
  });
  const { isMobile } = usePlatformOS();
  // nested pages: drag this row onto another page, or drop another page on it
  const { isDragging, isDropTarget } = usePageRowDnd({
    pageId,
    storeType,
    rowRef,
    isEnabled: isDragAndDropEnabled && !isMobile,
  });
  // handle page check
  if (!page) return null;
  // derived values
  const { name, logo_props, getRedirectionLink } = page;
  const hasSubPages = subPageCount > 0;

  // the row is a link, so the toggle must not navigate
  const handleToggle = (e: React.MouseEvent | React.KeyboardEvent) => {
    e.preventDefault();
    e.stopPropagation();
    togglePageInTree(pageId);
  };

  return (
    <div
      ref={rowRef}
      className={cn("relative", { "opacity-50": isDragging })}
      title={isDropTarget ? t("nested_pages.tree.drop_under_page", { name: getPageName(name) }) : undefined}
    >
      {isDropTarget && (
        <div className="pointer-events-none absolute inset-0 z-10 rounded-sm border border-accent-strong bg-accent-subtle/40" />
      )}
      <ListItem
        prependTitleElement={
          <span className="flex items-center gap-1" style={{ paddingLeft: depth * INDENT_PER_LEVEL_PX }}>
            {hasSubPages ? (
              <span
                // oxlint-disable-next-line jsx-a11y/prefer-tag-over-role -- the row is a link, and a <button> may not be nested inside a link
                role="button"
                tabIndex={0}
                aria-label={isExpanded ? t("nested_pages.tree.collapse") : t("nested_pages.tree.expand")}
                aria-expanded={isExpanded}
                className="grid size-5 shrink-0 cursor-pointer place-items-center rounded-sm text-tertiary hover:bg-layer-transparent-hover"
                onClick={handleToggle}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") handleToggle(e);
                }}
              >
                <ChevronRightOutline className={cn("size-3.5 transition-transform", { "rotate-90": isExpanded })} />
              </span>
            ) : (
              <span className="size-5 shrink-0" aria-hidden />
            )}
            <span className="grid size-6 shrink-0 place-items-center">
              {logo_props?.in_use ? (
                <Logo logo={logo_props} size={16} type="lucide" />
              ) : (
                <PagesOutline className="size-4 text-tertiary" />
              )}
            </span>
          </span>
        }
        appendTitleElement={
          hasSubPages && !isExpanded ? (
            <span
              className="text-body-xs-regular text-tertiary"
              title={t("nested_pages.tree.sub_page_count", { count: subPageCount })}
            >
              {subPageCount}
            </span>
          ) : undefined
        }
        title={getPageName(name)}
        leftElementClassName="gap-2"
        itemLink={getRedirectionLink()}
        actionableItems={<BlockItemAction page={page} parentRef={parentRef} storeType={storeType} />}
        isMobile={isMobile}
        parentRef={parentRef}
      />
    </div>
  );
});
