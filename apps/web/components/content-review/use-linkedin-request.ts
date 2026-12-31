/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
// plane imports
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
// services
import type { TConnections } from "@/services/content-review.service";
// local imports
import { useConnections } from "./use-connections";

// what the person can do something about. The other reasons are rare, and get a general text.
const PROBLEMS = [
  "cancelled",
  "no_permission",
  "other_account",
  "refused",
  "same_account",
  "secret_needed",
  "unavailable",
] as const;

/** The text for a reason that the server gave. */
export const getLinkedInProblem = (code: string | null | undefined) =>
  `content_review.linkedin.error.${PROBLEMS.find((known) => known === code) ?? "unknown"}` as const;

/** Changes the LinkedIn connections, one request at a time, and shows what goes wrong. */
export function useLinkedInRequest<TAction extends string>(workspaceSlug: string, projectId: string) {
  // states
  const [pending, setPending] = useState<TAction | undefined>(undefined);
  // hooks
  const { t } = useTranslation();
  const { mutate } = useConnections(workspaceSlug, projectId);

  const run = async (action: TAction, request: () => Promise<TConnections | void>) => {
    setPending(action);
    try {
      const next = await request();
      if (next) await mutate(next, { revalidate: false });
    } catch (error) {
      const { code } = (error ?? {}) as { code?: string };
      setToast({ type: "error", title: t("common.error.label"), message: t(getLinkedInProblem(code)) });
    } finally {
      setPending(undefined);
    }
  };

  return { pending, run };
}
