/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import { MovePageOutline } from "@makeplane/propel/icons";
// plane imports
import type { TContextMenuItem } from "@plane/blocks/context-menu";
import { useTranslation } from "@plane/i18n";
// components
import type { TPageActions } from "@/components/pages/dropdowns/actions";
// hooks
import type { EPageStoreType } from "@/hooks/store";
// store
import type { TPageInstance } from "@/store/pages/base-page";
// local imports
import { MovePageModal } from "./move-page-modal";
import { canMovePage } from "./use-move-page";

type Props = {
  page: TPageInstance;
  storeType: EPageStoreType;
};

/**
 * "Move under…" menu option and the picker it opens.
 * Render `modal` next to the menu that shows `option`.
 */
export const useMovePageOption = (
  props: Props
): { option: TContextMenuItem & { key: TPageActions }; modal: React.ReactNode } => {
  const { page, storeType } = props;
  // plane hooks
  const { t } = useTranslation();
  // states
  const [isModalOpen, setIsModalOpen] = useState(false);
  // derived values
  const isMovable = canMovePage(page);

  const option = useMemo(
    () => ({
      key: "move-under" as const,
      action: () => setIsModalOpen(true),
      title: t("nested_pages.move.menu_label"),
      icon: MovePageOutline,
      shouldRender: isMovable,
    }),
    [isMovable, t]
  );

  const modal = (
    <MovePageModal page={page} storeType={storeType} isOpen={isModalOpen} onClose={() => setIsModalOpen(false)} />
  );

  return { option, modal };
};
