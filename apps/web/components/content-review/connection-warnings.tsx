/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { Banner } from "@makeplane/propel/components/banner";
import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";
import { renderFormattedDate } from "@plane/utils";
// local imports
import { getPageNames, useConnections } from "./use-connections";

type Props = {
  onOpenSettings?: () => void;
  projectId: string;
  workspaceSlug: string;
};

/** Tells project admins what stops the numbers and the leads, before anybody misses points. */
export function ConnectionWarnings(props: Props) {
  const { onOpenSettings, projectId, workspaceSlug } = props;
  // hooks
  const { t } = useTranslation();
  const { data: connections } = useConnections(workspaceSlug, projectId);

  if (!connections) return null;
  const { linkedin, zoho } = connections;
  const problems: string[] = [];
  for (const account of linkedin.accounts) {
    const pages = getPageNames(account);
    // when an admin disconnects it, the secret is gone too, and nothing is wrong
    if (pages && account.has_secret && !account.is_connected)
      problems.push(t("content_review.warning.linkedin_ended", { pages }));
    else if (pages && account.expires_soon && account.expires_at)
      problems.push(
        t("content_review.warning.linkedin_expires", {
          pages,
          date: renderFormattedDate(new Date(account.expires_at)) ?? "",
        })
      );
    const problem = t("content_review.warning.linkedin_error", { message: account.last_error });
    // two accounts can have the same one, such as when LinkedIn does not answer
    if (account.last_error && !problems.includes(problem)) problems.push(problem);
  }
  if (zoho.last_error) problems.push(t("content_review.warning.zoho_error", { message: zoho.last_error }));
  if (linkedin.unconnected_posts.length > 0)
    problems.push(t("content_review.warning.unconnected_posts", { count: linkedin.unconnected_posts.length }));
  if (zoho.unassigned_leads.length > 0)
    problems.push(t("content_review.warning.unassigned_leads", { count: zoho.unassigned_leads.length }));
  if (problems.length === 0) return null;

  return (
    <Banner
      placement="inline"
      variant="warning"
      title={t("content_review.warning.title")}
      description={
        <span className="block space-y-1 break-words">
          {problems.map((problem) => (
            <span key={problem} className="block">
              {problem}
            </span>
          ))}
        </span>
      }
      actions={
        onOpenSettings ? (
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            label={t("content_review.warning.open")}
            onClick={onOpenSettings}
          />
        ) : undefined
      }
    />
  );
}
