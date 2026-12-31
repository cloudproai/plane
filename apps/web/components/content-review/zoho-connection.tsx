/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { Banner } from "@makeplane/propel/components/banner";
import { Button } from "@makeplane/propel/components/button";
import { InputField } from "@makeplane/propel/components/input-field";
import { SelectField } from "@makeplane/propel/components/select-field";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { calculateTimeAgo } from "@plane/utils";
// hooks
import { useMember } from "@/hooks/store/use-member";
// services
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { DisconnectButton } from "./disconnect-button";
import { useConnections } from "./use-connections";

const contentReviewService = new ContentReviewService();

// the ends of Zoho's addresses. A company's data is in only one of them.
const REGIONS = ["com", "eu", "in", "com.au", "jp", "ca", "sa", "com.cn"];

type Props = {
  projectId: string;
  workspaceSlug: string;
};

/** Connects the project to Zoho CRM, so that verified leads earn points. */
export const ZohoConnection = observer(function ZohoConnection(props: Props) {
  const { projectId, workspaceSlug } = props;
  // states
  const [region, setRegion] = useState<string | undefined>(undefined);
  const [clientId, setClientId] = useState<string | undefined>(undefined);
  const [clientSecret, setClientSecret] = useState("");
  const [code, setCode] = useState("");
  // the id of a lead while it is assigned
  const [pending, setPending] = useState<string | undefined>(undefined);
  // hooks
  const { t } = useTranslation();
  const {
    getUserDetails,
    project: { getProjectMemberIds },
  } = useMember();
  const { data: connections, mutate } = useConnections(workspaceSlug, projectId);

  if (!connections) return null;
  const { zoho } = connections;
  const shownRegion = region ?? (zoho.region || REGIONS[0]);
  const shownClientId = clientId ?? zoho.client_id;
  const memberIds = getProjectMemberIds(projectId, true) ?? [];

  const run = async (action: string, request: () => Promise<unknown>) => {
    setPending(action);
    try {
      await request();
    } catch (error) {
      const { code: reason, error: message } = (error ?? {}) as { code?: string; error?: string };
      setToast({
        type: "error",
        title: t("common.error.label"),
        message:
          reason === "zoho_refused" && message
            ? t("content_review.zoho.refused", { message })
            : t("content_review.zoho.error"),
      });
    } finally {
      setPending(undefined);
    }
  };

  const handleConnect = () =>
    run("connect", async () => {
      const next = await contentReviewService.connectZoho(workspaceSlug, projectId, {
        region: shownRegion,
        client_id: shownClientId.trim(),
        client_secret: clientSecret.trim(),
        code: code.trim(),
      });
      setClientId(undefined);
      setClientSecret("");
      setCode("");
      await mutate(next, { revalidate: false });
    });

  const handleSync = () =>
    run("sync", async () => {
      await contentReviewService.syncConnections(workspaceSlug, projectId);
      setToast({ type: "success", title: t("common.success"), message: t("content_review.connection.sync_started") });
      // it runs in the background, and usually takes a few seconds
      window.setTimeout(() => void mutate(), 5000);
    });

  return (
    <section className="max-w-xl space-y-4 px-page-x pb-6">
      <h2 className="border-t border-subtle pt-6 text-body-sm-semibold text-primary">
        {t("content_review.zoho.title")}
      </h2>
      <p className="text-body-xs-regular text-secondary">
        {t(zoho.is_connected ? "content_review.zoho.connected" : "content_review.zoho.description")}
      </p>
      {zoho.last_error && (
        <Banner
          placement="inline"
          variant="danger"
          title={t("content_review.connection.last_error")}
          description={<span className="break-words">{zoho.last_error}</span>}
        />
      )}
      {!zoho.is_connected && (
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            void handleConnect();
          }}
        >
          <SelectField<string>
            name="zoho_region"
            size="lg"
            label={t("content_review.zoho.region")}
            hint={t("content_review.zoho.region_hint")}
            value={shownRegion}
            onValueChange={(value) => {
              if (value) setRegion(value);
            }}
            options={REGIONS.map((ending) => ({
              value: ending,
              label: ending === "ca" ? "zohocloud.ca" : `zoho.${ending}`,
            }))}
            disabled={!!pending}
          />
          <InputField
            size="lg"
            orientation="vertical"
            name="zoho_client_id"
            label={t("content_review.connection.client_id")}
            maxLength={255}
            autoComplete="off"
            value={shownClientId}
            onChange={(e) => setClientId(e.target.value)}
            disabled={!!pending}
          />
          <InputField
            size="lg"
            orientation="vertical"
            type="password"
            name="zoho_client_secret"
            label={t("content_review.connection.client_secret")}
            hint={t("content_review.connection.secret_hint")}
            maxLength={1000}
            autoComplete="new-password"
            value={clientSecret}
            onChange={(e) => setClientSecret(e.target.value)}
            disabled={!!pending}
          />
          <InputField
            size="lg"
            orientation="vertical"
            name="zoho_code"
            label={t("content_review.zoho.code")}
            hint={t("content_review.zoho.code_hint")}
            maxLength={1000}
            autoComplete="off"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            disabled={!!pending}
          />
          <Button
            type="submit"
            variant="primary"
            size="sm"
            stretch="auto"
            label={t("content_review.zoho.connect")}
            loading={pending === "connect"}
            disabled={!shownClientId.trim() || !clientSecret.trim() || !code.trim()}
          />
        </form>
      )}
      {zoho.is_connected && (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            label={t("content_review.connection.sync")}
            onClick={handleSync}
            loading={pending === "sync"}
          />
          <DisconnectButton
            title={t("content_review.zoho.disconnect_title")}
            description={t("content_review.zoho.disconnect_description")}
            onConfirm={() =>
              run("disconnect", async () => {
                const next = await contentReviewService.disconnectZoho(workspaceSlug, projectId);
                await mutate(next, { revalidate: false });
              })
            }
          />
          {zoho.last_synced_at && (
            <span className="text-caption-md-regular text-tertiary">
              {t("content_review.connection.last_synced", { time: calculateTimeAgo(zoho.last_synced_at) })}
            </span>
          )}
        </div>
      )}
      {zoho.unassigned_leads.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-body-xs-medium text-primary">{t("content_review.zoho.unassigned")}</h3>
          <p className="text-caption-md-regular text-tertiary">{t("content_review.zoho.unassigned_hint")}</p>
          <ul className="divide-y divide-subtle rounded-lg border border-subtle">
            {zoho.unassigned_leads.map((lead) => (
              <li key={lead.id} className="flex flex-wrap items-center justify-between gap-3 p-3">
                <div className="min-w-0 space-y-1 text-caption-md-regular text-tertiary">
                  <p className="text-body-xs-regular break-words text-primary">
                    {lead.company || t("content_review.leaderboard.lead_without_name")}
                  </p>
                  <p>
                    {t(`content_review.leaderboard.lead_${lead.stage}`)}
                    {" · "}
                    {lead.sourced_by
                      ? t("content_review.zoho.sourced_by", { name: lead.sourced_by })
                      : t("content_review.zoho.sourced_by_nobody")}
                  </p>
                </div>
                <div className="w-72 max-w-full">
                  <SelectField<string>
                    name={`lead_${lead.id}`}
                    size="lg"
                    aria-label={t("content_review.zoho.assign_label", { company: lead.company })}
                    placeholder={t("content_review.zoho.assign")}
                    value={null}
                    onValueChange={(userId) => {
                      if (userId)
                        void run(lead.id, async () => {
                          const next = await contentReviewService.assignLead(workspaceSlug, projectId, lead.id, userId);
                          await mutate(next, { revalidate: false });
                        });
                    }}
                    options={memberIds.map((userId) => ({
                      value: userId,
                      label: getUserDetails(userId)?.display_name || t("unknown_user"),
                    }))}
                    disabled={!!pending}
                  />
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
});
