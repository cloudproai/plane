/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TSlashCommandAdditionalOption } from "@/extensions/slash-commands/root";

export type IEditorExtensionOptions = unknown;

// may be left out (undefined), as it could be when this type was `unknown`
export type IEditorPropsExtended =
  | {
      /** extra slash commands added by the app (for example "/page" in the page editor) */
      slashCommandAdditionalOptions?: TSlashCommandAdditionalOption[];
    }
  | undefined;

export type ICollaborativeDocumentEditorPropsExtended = unknown;

export type TExtendedEditorCommands = never;

export type TExtendedCommandExtraProps = unknown;

export type TExtendedEditorRefApi = unknown;
