/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { ReactNodeViewRenderer } from "@tiptap/react";
import { v4 as uuidv4 } from "uuid";
// constants
import { ACCEPTED_VIDEO_MIME_TYPES } from "@/constants/config";
// helpers
import { isFileValid } from "@/helpers/file";
import { insertEmptyParagraphAtNodeBoundaries } from "@/helpers/insert-empty-paragraph-at-node-boundary";
// types
import type { TFileHandler } from "@/types";
// local imports
import { VideoExtensionConfig } from "./extension-config";
import { VideoNodeView } from "./node-view";
import type { TVideoNodeViewProps } from "./node-view";

export const VideoExtension = (fileHandler: TFileHandler) =>
  VideoExtensionConfig.extend({
    selectable: true,
    draggable: true,

    addOptions() {
      return { fileHandler };
    },

    addStorage() {
      return {
        newBlocks: new Map(),
        deletedImageSet: new Map(),
        markdown: { serialize() {} },
      };
    },

    addCommands() {
      return {
        insertVideo:
          ({ file, pos }) =>
          ({ commands }) => {
            const isAllowed =
              !file ||
              isFileValid({
                acceptedMimeTypes: ACCEPTED_VIDEO_MIME_TYPES,
                file,
                maxFileSize: fileHandler.validation.maxVideoFileSize ?? 0,
                onError: (_error, message) => alert(message),
              });
            if (!isAllowed) return false;

            const id = uuidv4();
            this.storage.newBlocks.set(id, { file });
            const content = { type: this.name, attrs: { id } };
            return pos === undefined ? commands.insertContent(content) : commands.insertContentAt(pos, content);
          },
      };
    },

    addKeyboardShortcuts() {
      return {
        ArrowDown: insertEmptyParagraphAtNodeBoundaries("down", this.name),
        ArrowUp: insertEmptyParagraphAtNodeBoundaries("up", this.name),
      };
    },

    addNodeView() {
      return ReactNodeViewRenderer((props) => (
        <VideoNodeView {...props} node={props.node as TVideoNodeViewProps["node"]} />
      ));
    },
  });
