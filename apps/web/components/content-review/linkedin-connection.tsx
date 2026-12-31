/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback } from "react";
// plane imports
import { Banner } from "@makeplane/propel/components/banner";
import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
// services
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { LinkedInAccount } from "./linkedin-account";
import { PagePost } from "./post-choices";
import { useConnections } from "./use-connections";
import { getLinkedInProblem, useLinkedInRequest } from "./use-linkedin-request";

const contentReviewService = new ContentReviewService();

type Props = {
  projectId: string;
  /** How the sign-in on LinkedIn ended, when the person comes back from there. */
  result: string | null;
  workspaceSlug: string;
};

/** Connects the project to its LinkedIn pages, so that Plane can publish approved posts and read their numbers. */
export function LinkedInConnection(props: Props) {
  const { projectId, result, workspaceSlug } = props;
  // hooks
  const { t } = useTranslation();
  const { data: connections, mutate } = useConnections(workspaceSlug, projectId);
  const { pending, run } = useLinkedInRequest<"add" | "sync">(workspaceSlug, projectId);
  // the section is far down the page, so the person who comes back from LinkedIn would not see how it went
  const showResult = useCallback(
    (section: HTMLElement | null) => {
      if (result) section?.scrollIntoView();
    },
    [result]
  );

  if (!connections) return null;
  const { accounts, redirect_uri: redirectUri, unconnected_posts: unconnectedPosts } = connections.linkedin;
  const connected = accounts.find((account) => account.is_connected);
  // one after the other: the new account has to be signed in before the next one
  const canAdd = connected && !accounts.some((account) => !account.is_connected && account.pages.length === 0);

  const handleAdd = (clientId: string) =>
    run("add", () =>
      contentReviewService.addLinkedInAccount(workspaceSlug, projectId, { client_id: clientId, client_secret: "" })
    );

  const handleSync = () =>
    run("sync", async () => {
      await contentReviewService.syncConnections(workspaceSlug, projectId);
      setToast({ type: "success", title: t("common.success"), message: t("content_review.connection.sync_started") });
      // it runs in the background, and usually takes a few seconds
      window.setTimeout(() => void mutate(), 5000);
    });

  return (
    <section ref={showResult} className="max-w-xl space-y-4 px-page-x pb-6">
      <h2 className="border-t border-subtle pt-6 text-body-sm-semibold text-primary">
        {t("content_review.linkedin.title")}
      </h2>
      {result === "connected" && connected && (
        <Banner placement="inline" variant="info" title={t("content_review.linkedin.connected_now")} />
      )}
      {result && result !== "connected" && (
        <Banner placement="inline" variant="danger" title={t(getLinkedInProblem(result))} />
      )}
      {!connected && <p className="text-body-xs-regular text-secondary">{t("content_review.linkedin.description")}</p>}

      {accounts.length === 0 && (
        <LinkedInAccount
          account={undefined}
          others={[]}
          projectId={projectId}
          redirectUri={redirectUri}
          workspaceSlug={workspaceSlug}
        />
      )}
      {accounts.map((account) => (
        <LinkedInAccount
          key={account.id}
          account={account}
          others={accounts.filter(({ id }) => id !== account.id)}
          projectId={projectId}
          redirectUri={redirectUri}
          workspaceSlug={workspaceSlug}
        />
      ))}

      {connected && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            {canAdd && (
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                label={t("content_review.linkedin.add_account")}
                onClick={() => handleAdd(connected.client_id)}
                loading={pending === "add"}
              />
            )}
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              label={t("content_review.connection.sync")}
              onClick={handleSync}
              loading={pending === "sync"}
            />
          </div>
          {canAdd && (
            <p className="text-caption-md-regular text-tertiary">{t("content_review.linkedin.add_account_hint")}</p>
          )}
        </div>
      )}

      {unconnectedPosts.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-body-xs-medium text-primary">{t("content_review.linkedin.unconnected")}</h3>
          <p className="text-caption-md-regular text-tertiary">{t("content_review.linkedin.unconnected_hint")}</p>
          <ul className="divide-y divide-subtle rounded-lg border border-subtle">
            {unconnectedPosts.map((post) => (
              <li key={post.id} className="p-3">
                <PagePost post={post} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
