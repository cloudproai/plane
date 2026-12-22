/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { RefObject } from "react";
import { useEffect, useRef, useState } from "react";
import { combine } from "@atlaskit/pragmatic-drag-and-drop/combine";
import {
  draggable,
  dropTargetForElements,
  monitorForElements,
} from "@atlaskit/pragmatic-drag-and-drop/element/adapter";
import { pointerOutsideOfPreview } from "@atlaskit/pragmatic-drag-and-drop/element/pointer-outside-of-preview";
import { setCustomNativeDragPreview } from "@atlaskit/pragmatic-drag-and-drop/element/set-custom-native-drag-preview";
import { observer } from "mobx-react";
import { createRoot } from "react-dom/client";
import { CornerLeftUpOutline, PagesOutline } from "@makeplane/propel/icons";
// plane imports
import { useTranslation } from "@plane/i18n";
import { cn, getPageName } from "@plane/utils";
// hooks
import type { EPageStoreType } from "@/hooks/store";
import { usePageStore } from "@/hooks/store";
// local imports
import { isPageInSubtree } from "./helpers";
import { canMovePage, useMovePage } from "./use-move-page";

const NESTED_PAGE_DRAG_TYPE = "nested-page";

type TNestedPageDragData = {
  type: typeof NESTED_PAGE_DRAG_TYPE;
  pageId: string;
};

const getDraggedPageId = (data: Record<string | symbol, unknown>): string | undefined =>
  data.type === NESTED_PAGE_DRAG_TYPE && typeof data.pageId === "string" ? data.pageId : undefined;

function PageDragPreview({ name }: { name: string }) {
  return (
    <div className="flex max-w-72 items-center gap-2 rounded-md border border-subtle bg-surface-1 px-3 py-2 text-body-xs-medium text-primary shadow-raised-200">
      <PagesOutline className="size-3.5 shrink-0 text-tertiary" />
      <span className="truncate">{name}</span>
    </div>
  );
}

type TPageRowDndArgs = {
  pageId: string;
  storeType: EPageStoreType;
  rowRef: RefObject<HTMLDivElement | null>;
  /** false on the archived tab and while searching */
  isEnabled: boolean;
};

/**
 * Makes a page row draggable, and a drop target: dropping a page on a row moves it under that page.
 * A page cannot be dropped on itself, on its current parent, or on one of its own sub-pages.
 */
export const usePageRowDnd = (args: TPageRowDndArgs) => {
  const { pageId, storeType, rowRef, isEnabled } = args;
  // states
  const [isDragging, setIsDragging] = useState(false);
  const [isDropTarget, setIsDropTarget] = useState(false);
  // store hooks
  const { getPageById } = usePageStore(storeType);
  // hooks
  const movePage = useMovePage();
  // keep the latest values for the drag handlers without re-registering them
  const latest = useRef({ getPageById, movePage });
  latest.current = { getPageById, movePage };

  const page = getPageById(pageId);
  const canDrag = isEnabled && !!page && canMovePage(page);
  const canReceive = isEnabled && !!page && !page.archived_at;

  useEffect(() => {
    const element = rowRef.current;
    if (!element || (!canDrag && !canReceive)) return;

    const getParentId = (id: string) => latest.current.getPageById(id)?.parent;
    const cleanups: (() => void)[] = [];

    if (canDrag) {
      cleanups.push(
        draggable({
          element,
          getInitialData: (): TNestedPageDragData => ({ type: NESTED_PAGE_DRAG_TYPE, pageId }),
          onDragStart: () => setIsDragging(true),
          onDrop: () => setIsDragging(false),
          onGenerateDragPreview: ({ nativeSetDragImage }) => {
            setCustomNativeDragPreview({
              getOffset: pointerOutsideOfPreview({ x: "12px", y: "8px" }),
              render: ({ container }) => {
                const root = createRoot(container);
                root.render(<PageDragPreview name={getPageName(latest.current.getPageById(pageId)?.name)} />);
                return () => root.unmount();
              },
              nativeSetDragImage,
            });
          },
        })
      );
    }

    if (canReceive) {
      cleanups.push(
        dropTargetForElements({
          element,
          canDrop: ({ source }) => {
            const draggedPageId = getDraggedPageId(source.data);
            if (!draggedPageId || draggedPageId === pageId) return false;
            if (getParentId(draggedPageId) === pageId) return false;
            return !isPageInSubtree(pageId, draggedPageId, getParentId);
          },
          onDragEnter: () => setIsDropTarget(true),
          onDragLeave: () => setIsDropTarget(false),
          onDrop: ({ source }) => {
            setIsDropTarget(false);
            const draggedPageId = getDraggedPageId(source.data);
            const draggedPage = draggedPageId ? latest.current.getPageById(draggedPageId) : undefined;
            if (draggedPage) void latest.current.movePage(draggedPage, pageId);
          },
        })
      );
    }

    return combine(...cleanups);
  }, [pageId, rowRef, canDrag, canReceive]);

  return { isDragging, isDropTarget };
};

/** The id of the page being dragged in the tree, or null when nothing is being dragged. */
const useDraggedPageId = () => {
  const [draggedPageId, setDraggedPageId] = useState<string | null>(null);

  useEffect(
    () =>
      monitorForElements({
        canMonitor: ({ source }) => !!getDraggedPageId(source.data),
        onDragStart: ({ source }) => setDraggedPageId(getDraggedPageId(source.data) ?? null),
        onDrop: () => setDraggedPageId(null),
      }),
    []
  );

  return draggedPageId;
};

type TTopLevelDropZoneProps = {
  storeType: EPageStoreType;
};

/**
 * Bar at the end of the list: dropping a sub-page on it makes it a top-level page.
 * It is always there (and ready to take a drop) but only shown while a sub-page is being dragged; then it
 * also stays in view at the bottom of the list while the list scrolls. Being there from the start means a
 * quick drag that ends on it still lands.
 */
export const TopLevelDropZone = observer(function TopLevelDropZone(props: TTopLevelDropZoneProps) {
  const { storeType } = props;
  // plane hooks
  const { t } = useTranslation();
  // refs
  const zoneRef = useRef<HTMLDivElement>(null);
  // states
  const [isOver, setIsOver] = useState(false);
  // store hooks
  const { getPageById } = usePageStore(storeType);
  // hooks
  const movePage = useMovePage();
  const draggedPageId = useDraggedPageId();
  const latest = useRef({ getPageById, movePage });
  latest.current = { getPageById, movePage };
  // derived values
  const isActive = !!draggedPageId && !!getPageById(draggedPageId)?.parent;

  useEffect(() => {
    const element = zoneRef.current;
    if (!element) return;
    return dropTargetForElements({
      element,
      // only sub-pages can become top-level pages
      canDrop: ({ source }) => {
        const pageId = getDraggedPageId(source.data);
        return !!pageId && !!latest.current.getPageById(pageId)?.parent;
      },
      onDragEnter: () => setIsOver(true),
      onDragLeave: () => setIsOver(false),
      onDrop: ({ source }) => {
        setIsOver(false);
        const pageId = getDraggedPageId(source.data);
        const page = pageId ? latest.current.getPageById(pageId) : undefined;
        if (page) void latest.current.movePage(page, null);
      },
    });
  }, []);

  return (
    <div
      className={cn("px-3 py-2 transition-opacity", isActive ? "sticky bottom-0 z-10 bg-surface-1" : "opacity-0")}
      aria-hidden={!isActive}
    >
      <div
        ref={zoneRef}
        className={cn(
          "flex items-center justify-center gap-2 rounded-md border border-dashed border-subtle py-3 text-body-xs-medium text-tertiary transition-colors",
          { "border-accent-strong bg-accent-subtle text-primary": isOver }
        )}
      >
        <CornerLeftUpOutline className="size-3.5" />
        {t("nested_pages.tree.drop_at_top_level")}
      </div>
    </div>
  );
});
