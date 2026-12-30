/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { VideoOutline } from "@makeplane/propel/icons";
// extensions
import type { TSlashCommandAdditionalOption } from "@/extensions";
// types
import type { IEditorProps } from "@/types";

type Props = Pick<IEditorProps, "disabledExtensions" | "flaggedExtensions">;

export const coreEditorAdditionalSlashCommandOptions = (props: Props): TSlashCommandAdditionalOption[] => {
  const { disabledExtensions } = props;
  const options: TSlashCommandAdditionalOption[] = [];
  if (!disabledExtensions?.includes("video")) {
    options.push({
      commandKey: "video",
      key: "video",
      title: "Video",
      icon: <VideoOutline className="size-3.5" />,
      description: "Upload a video",
      searchTerms: ["movie", "film", "clip", "recording", "mp4", "media", "upload"],
      command: ({ editor, range }) => editor.chain().focus().deleteRange(range).insertVideo({}).run(),
      section: "general",
      pushAfter: "image",
    });
  }
  return options;
};
