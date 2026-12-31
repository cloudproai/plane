/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
// plane imports
import { Banner } from "@makeplane/propel/components/banner";
import { Button } from "@makeplane/propel/components/button";
import { CheckboxField } from "@makeplane/propel/components/checkbox-field";
import { InputField } from "@makeplane/propel/components/input-field";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { calculateTimeAgo, cn, copyTextToClipboard, renderFormattedDate } from "@plane/utils";
// services
import type { TLinkedInAccount } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { DisconnectButton } from "./disconnect-button";
import { getPageNames } from "./use-connections";
import { useLinkedInRequest } from "./use-linkedin-request";

const contentReviewService = new ContentReviewService();

type Props = {
  /** Not there before the keys of the first account are saved. */
  account: TLinkedInAccount | undefined;
  /** The other accounts of the project. When there are any, this one is shown in a box with a name. */
  others: TLinkedInAccount[];
  projectId: string;
  redirectUri: string;
  workspaceSlug: string;
};

/** One LinkedIn account: its keys, signing in, and which of its pages the project uses. */
export function LinkedInAccount(props: Props) {
  const { account, others, projectId, redirectUri, workspaceSlug } = props;
  // states
  const [clientId, setClientId] = useState(account?.client_id ?? "");
  const [clientSecret, setClientSecret] = useState("");
  const [wantsOtherApp, setWantsOtherApp] = useState(false);
  // hooks
  const { t } = useTranslation();
  const { pending, run } = useLinkedInRequest<"save" | "sign_in" | "pages" | "remove">(workspaceSlug, projectId);
  // derived values
  const isConnected = !!account?.is_connected;
  const pages = account?.pages ?? [];
  const pageNames = account ? getPageNames(account) : "";
  const isNamed = others.length > 0;
  const isNew = isNamed && !isConnected && pages.length === 0;
  // several accounts can use one LinkedIn app, and its secret is only entered once
  const isKnownApp = [account, ...others].some((other) => other?.has_secret && other.client_id === clientId.trim());
  const isSaved = !!account?.has_secret && clientId.trim() === account.client_id && !clientSecret;
  const showsKeys = !isConnected && !(isNew && account?.has_secret && !wantsOtherApp);

  const handleSave = () =>
    run("save", async () => {
      const keys = { client_id: clientId, client_secret: clientSecret };
      const next = account
        ? await contentReviewService.updateLinkedInAccount(workspaceSlug, projectId, account.id, keys)
        : await contentReviewService.addLinkedInAccount(workspaceSlug, projectId, keys);
      setClientId(clientId.trim());
      setClientSecret("");
      return next;
    });

  if (!account)
    return (
      <LinkedInKeys
        clientId={clientId}
        clientSecret={clientSecret}
        hasSecret={isKnownApp}
        isPending={!!pending}
        isSaved={isSaved}
        onClientIdChange={setClientId}
        onClientSecretChange={setClientSecret}
        onSave={handleSave}
        redirectUri={redirectUri}
      />
    );

  const handleSignIn = () =>
    run("sign_in", async () => {
      const { url } = await contentReviewService.startLinkedInSignIn(workspaceSlug, projectId, account.id);
      window.location.assign(url);
    });

  const handlePageChange = (pageId: string, isActive: boolean) =>
    run("pages", () =>
      contentReviewService.updateLinkedInAccount(workspaceSlug, projectId, account.id, {
        active_page_ids: pages.filter((page) => (page.id === pageId ? isActive : page.is_active)).map(({ id }) => id),
      })
    );

  const handleRemove = () =>
    run("remove", () => contentReviewService.disconnectLinkedInAccount(workspaceSlug, projectId, account.id));

  return (
    <div className={cn("space-y-4", isNamed && "rounded-lg border border-subtle p-4")}>
      {isNamed && (
        <h3 className="text-body-xs-medium break-words text-primary">
          {pageNames || t("content_review.linkedin.new_account")}
        </h3>
      )}
      {isConnected && (
        <p className="text-body-xs-regular text-secondary">
          {t("content_review.linkedin.connected", {
            date: renderFormattedDate(account.expires_at ? new Date(account.expires_at) : null) ?? "",
          })}
        </p>
      )}
      {isNew && <p className="text-body-xs-regular text-secondary">{t("content_review.linkedin.new_account_hint")}</p>}
      {isNamed && !isConnected && !isNew && (
        <p className="text-body-xs-regular text-secondary">{t("content_review.linkedin.not_connected")}</p>
      )}
      {isConnected && account.expires_soon && (
        <Banner placement="inline" variant="warning" title={t("content_review.linkedin.expires_soon")} />
      )}
      {account.last_error && (
        <Banner
          placement="inline"
          variant="danger"
          title={t("content_review.connection.last_error")}
          description={<span className="break-words whitespace-pre-line">{account.last_error}</span>}
        />
      )}

      {isConnected && (
        <fieldset className="space-y-2" disabled={!!pending}>
          <legend className="text-body-xs-medium text-primary">{t("content_review.linkedin.pages")}</legend>
          {pages.length === 0 && (
            <p className="text-body-xs-regular text-secondary">{t("content_review.linkedin.no_pages")}</p>
          )}
          {pages.map((page) => (
            <CheckboxField
              key={page.id}
              size="lg"
              name={`linkedin_page_${page.id}`}
              label={page.name}
              checked={page.is_active}
              onCheckedChange={(checked) => handlePageChange(page.id, checked)}
              disabled={!!pending}
            />
          ))}
          <p className="text-caption-md-regular text-tertiary">{t("content_review.linkedin.pages_hint")}</p>
          {pages.length > 0 && !pages.some((page) => page.is_active) && (
            <Banner placement="inline" variant="warning" title={t("content_review.linkedin.choose_page")} />
          )}
        </fieldset>
      )}

      {showsKeys && (
        <LinkedInKeys
          clientId={clientId}
          clientSecret={clientSecret}
          hasSecret={isKnownApp}
          isPending={!!pending}
          isSaved={isSaved}
          onClientIdChange={setClientId}
          onClientSecretChange={setClientSecret}
          onSave={handleSave}
          redirectUri={redirectUri}
        />
      )}

      <div className="flex flex-wrap items-center gap-2">
        {(isConnected || isSaved) && (
          <Button
            variant={isConnected ? "secondary" : "primary"}
            size="sm"
            stretch="auto"
            label={t(isConnected ? "content_review.linkedin.connect_again" : "content_review.linkedin.connect")}
            onClick={handleSignIn}
            loading={pending === "sign_in"}
          />
        )}
        {isNew && !showsKeys && (
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            label={t("content_review.linkedin.other_app")}
            onClick={() => setWantsOtherApp(true)}
            disabled={!!pending}
          />
        )}
        {isNew ? (
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            label={t("content_review.linkedin.remove_account")}
            onClick={handleRemove}
            loading={pending === "remove"}
          />
        ) : (
          account.has_secret && (
            <DisconnectButton
              title={
                isNamed && pageNames
                  ? t("content_review.linkedin.disconnect_account_title", { pages: pageNames })
                  : t("content_review.linkedin.disconnect_title")
              }
              description={t("content_review.linkedin.disconnect_description")}
              onConfirm={handleRemove}
            />
          )
        )}
        {account.last_synced_at && (
          <span className="text-caption-md-regular text-tertiary">
            {t("content_review.connection.last_synced", { time: calculateTimeAgo(account.last_synced_at) })}
          </span>
        )}
      </div>
    </div>
  );
}

type KeysProps = {
  clientId: string;
  clientSecret: string;
  /** Whether the server knows the secret of this app. */
  hasSecret: boolean;
  isPending: boolean;
  isSaved: boolean;
  onClientIdChange: (value: string) => void;
  onClientSecretChange: (value: string) => void;
  onSave: () => Promise<void>;
  redirectUri: string;
};

/** The keys of the company's LinkedIn app, and the address that the app has to know. */
function LinkedInKeys(props: KeysProps) {
  const {
    clientId,
    clientSecret,
    hasSecret,
    isPending,
    isSaved,
    onClientIdChange,
    onClientSecretChange,
    onSave,
    redirectUri,
  } = props;
  // hooks
  const { t } = useTranslation();

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        void onSave();
      }}
    >
      <div className="space-y-2">
        <InputField
          size="lg"
          orientation="vertical"
          name="linkedin_redirect_uri"
          label={t("content_review.linkedin.redirect_uri")}
          hint={t("content_review.linkedin.redirect_uri_hint")}
          value={redirectUri}
          readOnly
        />
        <Button
          variant="secondary"
          size="sm"
          stretch="auto"
          label={t("content_review.linkedin.copy_redirect_uri")}
          onClick={async () => {
            await copyTextToClipboard(redirectUri);
            setToast({
              type: "success",
              title: t("common.success"),
              message: t("content_review.linkedin.redirect_uri_copied"),
            });
          }}
        />
      </div>
      <InputField
        size="lg"
        orientation="vertical"
        name="linkedin_client_id"
        label={t("content_review.connection.client_id")}
        hint={t("content_review.linkedin.client_id_hint")}
        maxLength={255}
        autoComplete="off"
        value={clientId}
        onChange={(e) => onClientIdChange(e.target.value)}
        disabled={isPending}
      />
      <InputField
        size="lg"
        orientation="vertical"
        type="password"
        name="linkedin_client_secret"
        label={t("content_review.connection.client_secret")}
        hint={t(hasSecret ? "content_review.connection.secret_stored" : "content_review.connection.secret_hint")}
        maxLength={1000}
        autoComplete="new-password"
        value={clientSecret}
        onChange={(e) => onClientSecretChange(e.target.value)}
        disabled={isPending}
      />
      {!isSaved && (
        <Button
          type="submit"
          variant="secondary"
          size="md"
          stretch="auto"
          label={t("content_review.linkedin.save_keys")}
          loading={isPending}
          disabled={!clientId.trim() || (!clientSecret && !hasSecret)}
        />
      )}
    </form>
  );
}
