/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
// plane imports
import {
  AlertDialog,
  AlertDialogActions,
  AlertDialogBody,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogHeader,
  AlertDialogIntro,
  AlertDialogTitle,
} from "@makeplane/propel/components/alert-dialog";
import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";

type Props = {
  description: string;
  onConfirm: () => Promise<unknown>;
  title: string;
};

/** Ends a connection, after asking. */
export function DisconnectButton(props: Props) {
  const { description, onConfirm, title } = props;
  // states
  const [isOpen, setIsOpen] = useState(false);
  const [isPending, setIsPending] = useState(false);
  // hooks
  const { t } = useTranslation();

  const handleConfirm = async () => {
    setIsPending(true);
    await onConfirm();
    setIsPending(false);
    setIsOpen(false);
  };

  return (
    <>
      <Button
        variant="secondary"
        size="sm"
        stretch="auto"
        label={t("content_review.connection.disconnect")}
        onClick={() => setIsOpen(true)}
      />
      <AlertDialog open={isOpen} onOpenChange={setIsOpen}>
        <AlertDialogContent>
          <AlertDialogBody>
            <AlertDialogHeader>
              <AlertDialogIntro>
                <AlertDialogTitle>{title}</AlertDialogTitle>
                <AlertDialogDescription>{description}</AlertDialogDescription>
              </AlertDialogIntro>
            </AlertDialogHeader>
          </AlertDialogBody>
          <AlertDialogActions>
            <Button
              variant="secondary"
              size="md"
              stretch="auto"
              label={t("common.cancel")}
              onClick={() => setIsOpen(false)}
              disabled={isPending}
            />
            <Button
              variant="danger"
              size="md"
              stretch="auto"
              label={t("content_review.connection.disconnect")}
              onClick={handleConfirm}
              loading={isPending}
            />
          </AlertDialogActions>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
