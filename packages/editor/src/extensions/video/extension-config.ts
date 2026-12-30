/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { mergeAttributes, Node } from "@tiptap/core";
// constants
import { ADDITIONAL_EXTENSIONS } from "@/constants/extensions";
// local imports
import type { TInsertVideoArgs, TVideoAttributes, TVideoExtensionOptions, TVideoExtensionStorage } from "./types";

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    [ADDITIONAL_EXTENSIONS.VIDEO]: {
      insertVideo: (args: TInsertVideoArgs) => ReturnType;
    };
  }
  interface Storage {
    [ADDITIONAL_EXTENSIONS.VIDEO]: TVideoExtensionStorage;
  }
}

const DEFAULT_ATTRIBUTES: TVideoAttributes = { id: null, src: null, name: null, status: null };

// Without the player, so that the live server can use it too
export const VideoExtensionConfig = Node.create<TVideoExtensionOptions, TVideoExtensionStorage>({
  name: ADDITIONAL_EXTENSIONS.VIDEO,
  group: "block",
  atom: true,

  addAttributes() {
    return Object.fromEntries(Object.entries(DEFAULT_ATTRIBUTES).map(([name, value]) => [name, { default: value }]));
  },

  parseHTML() {
    return [{ tag: "video-component" }];
  },

  renderHTML({ HTMLAttributes }) {
    return ["video-component", mergeAttributes(HTMLAttributes)];
  },
});
