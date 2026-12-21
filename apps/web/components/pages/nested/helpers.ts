/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TPageFilterProps } from "@plane/types";

export type TPageTree = {
  /** pages shown at the top level, in the order they were given */
  rootIds: string[];
  /** parent page id => child page ids, in the order they were given */
  childIdsByParent: Record<string, string[]>;
};

/**
 * Builds a page tree from an ordered list of page ids.
 * A page whose parent is not in the list (filtered out, private, archived or deleted) is shown at the top level.
 * Pages caught in a parent loop are also shown at the top level, so no page is ever hidden.
 */
export const buildPageTree = (
  pageIds: string[],
  getParentId: (pageId: string) => string | null | undefined
): TPageTree => {
  const pageIdSet = new Set(pageIds);
  const rootIds: string[] = [];
  const childIdsByParent: Record<string, string[]> = {};

  for (const pageId of pageIds) {
    const parentId = getParentId(pageId);
    if (parentId && parentId !== pageId && pageIdSet.has(parentId)) {
      (childIdsByParent[parentId] ??= []).push(pageId);
    } else {
      rootIds.push(pageId);
    }
  }

  const reachableIds = new Set<string>();
  const markSubtreeReachable = (startId: string) => {
    const stack = [startId];
    while (stack.length > 0) {
      const currentId = stack.pop() as string;
      if (reachableIds.has(currentId)) continue;
      reachableIds.add(currentId);
      stack.push(...(childIdsByParent[currentId] ?? []));
    }
  };
  rootIds.forEach(markSubtreeReachable);
  for (const pageId of pageIds) {
    if (reachableIds.has(pageId)) continue;
    rootIds.push(pageId);
    markSubtreeReachable(pageId);
  }

  return { rootIds, childIdsByParent };
};

/**
 * Returns the ancestors of a page, top-level page first, by following `parent` through the store.
 * Stops at the first ancestor that is not loaded (for example a private page of someone else).
 */
export const getPageAncestors = <T extends { id?: string; parent?: string | null }>(
  page: T | undefined,
  getPageById: (pageId: string) => T | undefined
): T[] => {
  const ancestors: T[] = [];
  const visitedIds = new Set<string>(page?.id ? [page.id] : []);
  let parentId = page?.parent ?? null;
  while (parentId && !visitedIds.has(parentId)) {
    visitedIds.add(parentId);
    const parentPage = getPageById(parentId);
    if (!parentPage) break;
    ancestors.unshift(parentPage);
    parentId = parentPage.parent ?? null;
  }
  return ancestors;
};

/**
 * True when `pageId` is `rootPageId` itself or one of its sub-pages (at any depth).
 * Used to stop a page being moved under itself or under its own sub-pages.
 */
export const isPageInSubtree = (
  pageId: string,
  rootPageId: string,
  getParentId: (pageId: string) => string | null | undefined
): boolean => {
  const visitedIds = new Set<string>();
  let currentId: string | null | undefined = pageId;
  while (currentId && !visitedIds.has(currentId)) {
    if (currentId === rootPageId) return true;
    visitedIds.add(currentId);
    currentId = getParentId(currentId);
  }
  return false;
};

/** True when any page list filter (created by, labels, favorites, ...) is applied. */
export const hasActivePageFilters = (filters: TPageFilterProps | undefined): boolean =>
  !!filters && Object.values(filters).some((value) => (Array.isArray(value) ? value.length > 0 : !!value));
