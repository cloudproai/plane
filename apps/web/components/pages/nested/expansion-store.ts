/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { action, observable } from "mobx";

// which pages are expanded in the page tree; kept in local storage so it survives reloads
const STORAGE_KEY = "nested_pages_expanded_ids";

const readStoredIds = (): string[] => {
  if (typeof window === "undefined") return [];
  try {
    const value: unknown = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? "[]");
    return Array.isArray(value) ? value.filter((id): id is string => typeof id === "string") : [];
  } catch {
    return [];
  }
};

const persist = () => {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(Array.from(expandedPageIds)));
  } catch {
    // local storage unavailable: expansion is kept for this session only
  }
};

export const expandedPageIds = observable.set<string>(readStoredIds());

export const togglePageInTree = action((pageId: string) => {
  if (expandedPageIds.has(pageId)) expandedPageIds.delete(pageId);
  else expandedPageIds.add(pageId);
  persist();
});

export const expandPageInTree = action((pageId: string) => {
  if (expandedPageIds.has(pageId)) return;
  expandedPageIds.add(pageId);
  persist();
});
