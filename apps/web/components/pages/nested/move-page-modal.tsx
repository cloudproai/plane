/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Command } from "cmdk";
import { observer } from "mobx-react";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { CornerLeftUpOutline, LockOutline, PagesOutline, SearchOutline } from "@makeplane/propel/icons";
// plane imports
import { Logo } from "@plane/blocks/emoji-icon-picker";
import { EPageAccess } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { cn, getPageName } from "@plane/utils";
// hooks
import type { EPageStoreType } from "@/hooks/store";
import { usePageStore } from "@/hooks/store";
// store
import type { TPageInstance } from "@/store/pages/base-page";
// local imports
import { buildPageTree, isPageInSubtree } from "./helpers";
import { useMovePage } from "./use-move-page";

const INDENT_PER_LEVEL_PX = 16;
const TOP_LEVEL_VALUE = "__top_level__";

type TMoveTarget = {
  page: TPageInstance;
  depth: number;
};

/**
 * Every page that `movingPageId` may go under, in tree order (alphabetical within a level): pages that are
 * not archived, and not the moving page or one of its sub-pages.
 */
const getMoveTargets = (
  movingPageId: string,
  projectPageIds: string[],
  getPageById: (pageId: string) => TPageInstance | undefined
): TMoveTarget[] => {
  const getParentId = (pageId: string) => getPageById(pageId)?.parent;
  const candidateIds = projectPageIds.filter((pageId) => {
    const candidate = getPageById(pageId);
    return !!candidate && !candidate.archived_at && !isPageInSubtree(pageId, movingPageId, getParentId);
  });
  candidateIds.sort((a, b) => getPageName(getPageById(a)?.name).localeCompare(getPageName(getPageById(b)?.name)));
  const tree = buildPageTree(candidateIds, getParentId);

  const ordered: TMoveTarget[] = [];
  const visitedIds = new Set<string>();
  const addWithSubPages = (pageId: string, depth: number) => {
    const candidate = getPageById(pageId);
    if (!candidate || visitedIds.has(pageId)) return;
    visitedIds.add(pageId);
    ordered.push({ page: candidate, depth });
    (tree.childIdsByParent[pageId] ?? []).forEach((childId) => addWithSubPages(childId, depth + 1));
  };
  tree.rootIds.forEach((pageId) => addWithSubPages(pageId, 0));
  return ordered;
};

type Props = {
  page: TPageInstance;
  storeType: EPageStoreType;
  isOpen: boolean;
  onClose: () => void;
};

/** Picker to move a page under another page of the project, or to the top level. */
export const MovePageModal = observer(function MovePageModal(props: Props) {
  const { page, storeType, isOpen, onClose } = props;
  // plane hooks
  const { t } = useTranslation();
  // store hooks
  const { getCurrentProjectPageIds, getPageById } = usePageStore(storeType);
  // hooks
  const movePage = useMovePage();
  // derived values
  const projectId = page.project_ids?.[0];
  const currentParentId = page.parent ?? null;
  const targets =
    isOpen && page.id && projectId
      ? getMoveTargets(page.id, getCurrentProjectPageIds(projectId), (pageId) => getPageById(pageId))
      : [];

  const handleSelect = (parentId: string | null) => {
    onClose();
    if (parentId !== currentParentId) void movePage(page, parentId);
  };

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent size="md" aria-label={t("nested_pages.move.dialog.label")}>
        <Command
          className="flex flex-col"
          filter={(value, search) => (value.toLowerCase().includes(search.toLowerCase()) ? 1 : 0)}
        >
          <div className="border-b border-subtle px-4 pt-4 pb-3">
            <h3 className="text-body-sm-medium text-primary">
              {t("nested_pages.move.dialog.title", { name: getPageName(page.name) })}
            </h3>
            <p className="mt-0.5 text-body-xs-regular text-tertiary">{t("nested_pages.move.dialog.description")}</p>
            <div className="mt-3 flex items-center gap-2 rounded-md border border-subtle px-2 py-1.5">
              <SearchOutline className="size-3.5 shrink-0 text-placeholder" />
              <Command.Input
                placeholder={t("nested_pages.move.dialog.search_placeholder")}
                className="flex-1 bg-transparent text-body-xs-regular text-primary placeholder-(--text-color-placeholder) outline-none"
              />
            </div>
          </div>
          <Command.List className="vertical-scrollbar scrollbar-sm max-h-80 overflow-y-auto p-2">
            <Command.Empty className="px-2 py-6 text-center text-body-xs-regular text-tertiary">
              {t("nested_pages.move.dialog.no_results")}
            </Command.Empty>
            <Command.Item
              value={`${TOP_LEVEL_VALUE} top level no parent`}
              disabled={currentParentId === null}
              onSelect={() => handleSelect(null)}
            >
              <span className="flex min-w-0 flex-1 items-center gap-2 text-secondary">
                <CornerLeftUpOutline className="size-3.5 shrink-0 text-tertiary" />
                <span className="truncate">{t("nested_pages.move.dialog.top_level")}</span>
              </span>
              {currentParentId === null && (
                <span className="text-caption-sm-regular text-tertiary">{t("nested_pages.move.dialog.current")}</span>
              )}
            </Command.Item>
            {targets.map(({ page: target, depth }) => {
              const isCurrentParent = target.id === currentParentId;
              return (
                <Command.Item
                  key={target.id}
                  value={`${getPageName(target.name)} ${target.id}`}
                  disabled={isCurrentParent}
                  onSelect={() => handleSelect(target.id ?? null)}
                >
                  <span
                    className="flex min-w-0 flex-1 items-center gap-2 text-secondary"
                    style={{ paddingLeft: depth * INDENT_PER_LEVEL_PX }}
                  >
                    <span className="grid size-4 shrink-0 place-items-center">
                      {target.logo_props?.in_use ? (
                        <Logo logo={target.logo_props} size={14} type="lucide" />
                      ) : (
                        <PagesOutline className="size-3.5 text-tertiary" />
                      )}
                    </span>
                    <span className={cn("truncate", { "text-primary": isCurrentParent })}>
                      {getPageName(target.name)}
                    </span>
                    {target.access === EPageAccess.PRIVATE && (
                      <LockOutline
                        className="size-3 shrink-0 text-tertiary"
                        aria-label={t("nested_pages.move.dialog.private_page")}
                      />
                    )}
                  </span>
                  {isCurrentParent && (
                    <span className="text-caption-sm-regular text-tertiary">
                      {t("nested_pages.move.dialog.current")}
                    </span>
                  )}
                </Command.Item>
              );
            })}
          </Command.List>
        </Command>
      </DialogContent>
    </Dialog>
  );
});
