/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Node } from "@tiptap/core";
import type { ECustomImageStatus } from "@/extensions/custom-image/types";
// types
import type { TFileHandler } from "@/types";

export type TVideoAttributes = {
  id: string | null;
  /** The id of the uploaded file */
  src: string | null;
  /** The name of the uploaded file */
  name: string | null;
  /** Only set while a pasted video gets its own copy of the file */
  status: ECustomImageStatus | null;
};

export type TInsertVideoArgs = {
  /** Without a file, the block asks for one */
  file?: File;
  pos?: number;
};

export type TVideoExtensionOptions = {
  fileHandler: TFileHandler;
};

export type TVideoExtensionStorage = {
  /** What the new blocks have to do when they appear: upload this file, or ask for one. By the id of the block. */
  newBlocks: Map<string, { file?: File }>;
  /** The plugins that delete and restore files use this name for every kind of file */
  deletedImageSet: Map<string, boolean>;
  markdown: { serialize: () => void };
};

export type TVideoExtension = Node<TVideoExtensionOptions, TVideoExtensionStorage>;
