/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// extensions
import { getVideoBlockId } from "@/extensions/video/utils";
// helpers
import type { TAssetMetaDataRecord } from "@/helpers/assets";
// local imports
import { ADDITIONAL_EXTENSIONS } from "./extensions";

export const ADDITIONAL_ASSETS_META_DATA_RECORD: Partial<Record<ADDITIONAL_EXTENSIONS, TAssetMetaDataRecord>> = {
  [ADDITIONAL_EXTENSIONS.VIDEO]: (attrs) => {
    if (!attrs?.src) return;
    return {
      href: `#${getVideoBlockId(attrs.id ?? "")}`,
      id: attrs.id,
      name: attrs.name ?? "Video",
      src: attrs.src,
      type: ADDITIONAL_EXTENSIONS.VIDEO,
    };
  },
};
