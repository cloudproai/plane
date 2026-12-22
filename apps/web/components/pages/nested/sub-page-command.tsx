/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { FormEvent } from "react";
import { useEffect, useMemo, useRef, useState } from "react";
import { action, observable } from "mobx";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import { Button } from "@makeplane/propel/components/button";
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { InputField } from "@makeplane/propel/components/input-field";
import { PagesOutline } from "@makeplane/propel/icons";
// plane imports
import { setToast } from "@plane/blocks/toast";
import type { CommandProps, IEditorPropsExtended } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import { getPageName } from "@plane/utils";
// hooks
import type { EPageStoreType } from "@/hooks/store";
import { usePageStore } from "@/hooks/store";
// store
import type { TPageInstance } from "@/store/pages/base-page";
// local imports
import { expandPageInTree } from "./expansion-store";

type TCommandEditor = CommandProps["editor"];
type TSlashCommandAdditionalOption = NonNullable<
  NonNullable<IEditorPropsExtended>["slashCommandAdditionalOptions"]
>[number];

const MAX_TITLE_LENGTH = 255;

// the editor that ran "/page"; the dialog is open while it is set
const subPageCommandState = observable({ editor: null as TCommandEditor | null }, { editor: observable.ref });

const openSubPageDialog = action((editor: TCommandEditor) => {
  subPageCommandState.editor = editor;
});

const closeSubPageDialog = action(() => {
  subPageCommandState.editor = null;
});

/**
 * The "/page" slash command for the page editor. The list never changes, because the editor reads its
 * slash commands only once, when it is created. The editor reads the texts each time it shows the menu, so
 * they are looked up at that moment, in the current language.
 */
export const useSubPageSlashCommand = (): TSlashCommandAdditionalOption[] => {
  const { t } = useTranslation();
  // `t` is a new function on every render: keep the latest one without rebuilding the list
  const latestT = useRef(t);
  latestT.current = t;

  return useMemo(
    () => [
      {
        commandKey: "link",
        key: "sub-page",
        get title() {
          return latestT.current("nested_pages.create.slash_command.title");
        },
        get description() {
          return latestT.current("nested_pages.create.slash_command.description");
        },
        searchTerms: ["page", "sub-page", "subpage", "child page", "nested", "new page"],
        icon: <PagesOutline className="size-3.5" />,
        command: ({ editor, range }: CommandProps) => {
          editor.chain().focus().deleteRange(range).run();
          openSubPageDialog(editor);
        },
        section: "general",
        pushAfter: "callout",
      },
    ],
    []
  );
};

type TSubPageCommandDialogProps = {
  page: TPageInstance;
  storeType: EPageStoreType;
};

/**
 * Dialog opened by "/page": asks for a title, creates the sub-page (same access as this page), and puts a
 * link to it where "/page" was typed. You stay on the current page.
 */
export const SubPageCommandDialog = observer(function SubPageCommandDialog(props: TSubPageCommandDialogProps) {
  const { page, storeType } = props;
  // plane hooks
  const { t } = useTranslation();
  // states
  const [title, setTitle] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  // router
  const { workspaceSlug, projectId } = useParams();
  // store hooks
  const { canCurrentUserCreatePage, createPage } = usePageStore(storeType);
  // derived values
  const editor = subPageCommandState.editor;
  const isOpen = !!editor;
  const trimmedTitle = title.trim();
  const isTitleTooLong = trimmedTitle.length > MAX_TITLE_LENGTH;

  // people who cannot create pages get a message instead of the dialog
  useEffect(() => {
    if (!isOpen || canCurrentUserCreatePage) return;
    closeSubPageDialog();
    setToast({
      type: "error",
      title: t("toast.error"),
      message: t("nested_pages.create.no_permission_message"),
    });
  }, [isOpen, canCurrentUserCreatePage, t]);

  // close the dialog when leaving the page
  useEffect(() => () => closeSubPageDialog(), []);

  const handleClose = () => {
    if (isSubmitting) return;
    setTitle("");
    closeSubPageDialog();
    editor?.commands.focus();
  };

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!editor || !page.id || !trimmedTitle || isTitleTooLong || !workspaceSlug || !projectId) return;
    setIsSubmitting(true);
    try {
      const subPage = await createPage({ parent: page.id, access: page.access, name: trimmedTitle });
      if (!subPage?.id) throw new Error("Sub-page was not created.");
      const href = `${window.location.origin}/${workspaceSlug.toString()}/projects/${projectId.toString()}/pages/${subPage.id}`;
      editor
        .chain()
        .focus()
        .insertContent([
          { type: "text", text: trimmedTitle, marks: [{ type: "link", attrs: { href } }] },
          { type: "text", text: " " },
        ])
        .run();
      expandPageInTree(page.id);
      setToast({
        type: "success",
        title: t("nested_pages.create.success.title"),
        message: t("nested_pages.create.success.message", { name: getPageName(subPage.name) }),
      });
      setTitle("");
      closeSubPageDialog();
    } catch (error) {
      setToast({
        type: "error",
        title: t("toast.error"),
        message: (error as { error?: string } | undefined)?.error || t("nested_pages.create.error_message"),
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Dialog
      open={isOpen && canCurrentUserCreatePage}
      onOpenChange={(open) => {
        if (!open) handleClose();
      }}
    >
      <DialogContent size="sm" aria-label={t("nested_pages.create.dialog.title")}>
        <form onSubmit={handleSubmit} className="space-y-4 p-5">
          <div>
            <h3 className="text-body-sm-medium text-primary">{t("nested_pages.create.dialog.title")}</h3>
            <p className="mt-0.5 text-body-xs-regular text-tertiary">
              {t("nested_pages.create.dialog.description", { name: getPageName(page.name) })}
            </p>
          </div>
          <InputField
            id="sub-page-title"
            type="text"
            size="xl"
            orientation="vertical"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder={t("common.title")}
            error={
              isTitleTooLong ? t("nested_pages.create.dialog.name_max_length", { length: MAX_TITLE_LENGTH }) : undefined
            }
            required
          />
          <div className="flex items-center justify-end gap-2">
            <Button
              variant="secondary"
              size="md"
              stretch="auto"
              type="button"
              label={t("common.cancel")}
              onClick={handleClose}
              disabled={isSubmitting}
            />
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              type="submit"
              label={isSubmitting ? t("common.creating") : t("nested_pages.create.dialog.submit")}
              loading={isSubmitting}
              disabled={!trimmedTitle || isTitleTooLong}
            />
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
});
