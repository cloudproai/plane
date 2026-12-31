/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import { useSearchParams } from "next/navigation";
// plane imports
import { Banner } from "@makeplane/propel/components/banner";
import { Tab, Tabs, TabsList } from "@makeplane/propel/components/tabs";
import { EmptyStateCompact } from "@plane/blocks/empty-state";
import { useTranslation } from "@plane/i18n";
// hooks
import { useProjectState } from "@/hooks/store/use-project-state";
// local imports
import { Leaderboard } from "./leaderboard";
import type { TReviewFormValue } from "./review-form";
import { ReviewHistory } from "./review-history";
import { ReviewQueue } from "./review-queue";
import { ReviewSettings } from "./review-settings";
import { useReviewSettings } from "./use-review-settings";

const REVIEW_TABS = ["queue", "history", "leaderboard", "settings"] as const;
type TReviewTab = (typeof REVIEW_TABS)[number];

type Props = {
  projectId: string;
  workspaceSlug: string;
};

export const ContentReviewRoot = observer(function ContentReviewRoot(props: Props) {
  const { projectId, workspaceSlug } = props;
  // router
  const searchParams = useSearchParams();
  // states
  const [selectedTab, setSelectedTab] = useState<TReviewTab>(
    // other pages can link straight to a tab, as the project's state settings do
    REVIEW_TABS.find((tab) => tab === searchParams.get("tab")) ?? "queue"
  );
  const [forms, setForms] = useState<Record<string, TReviewFormValue>>({});
  // hooks
  const { t } = useTranslation();
  const { getProjectStates } = useProjectState();
  const { settings, states, isAdmin, error } = useReviewSettings(workspaceSlug, projectId);
  // derived values
  const canViewReviews = isAdmin || !!settings?.can_review;
  let activeTab = selectedTab;
  // everyone in the project may see the leaderboard, but not the reviews
  if (!canViewReviews) activeTab = "leaderboard";
  else if (selectedTab === "settings" && !isAdmin) activeTab = "queue";

  if (!settings || !getProjectStates(projectId)) {
    if (error)
      return (
        <div className="px-page-x py-5">
          <Banner placement="inline" variant="danger" title={t("content_review.load_error")} />
        </div>
      );
    // still loading
    return null;
  }

  return (
    <div className="flex size-full flex-col">
      <div className="shrink-0 border-b border-subtle px-page-x pt-2">
        <Tabs variant="underline" value={activeTab} onValueChange={(tab: TReviewTab) => setSelectedTab(tab)}>
          <TabsList>
            {canViewReviews && <Tab value="queue" label={t("content_review.queue")} />}
            {canViewReviews && <Tab value="history" label={t("content_review.history.title")} />}
            <Tab value="leaderboard" label={t("content_review.leaderboard.title")} />
            {isAdmin && <Tab value="settings" label={t("content_review.settings.title")} />}
          </TabsList>
        </Tabs>
      </div>
      <div className="min-h-0 flex-1">
        {activeTab === "queue" &&
          (states ? (
            <ReviewQueue
              forms={forms}
              inReviewState={states.inReview}
              onFormsChange={setForms}
              projectId={projectId}
              workspaceSlug={workspaceSlug}
            />
          ) : (
            <EmptyStateCompact
              assetKey="state"
              assetClassName="size-20"
              title={t("content_review.not_set_up_title")}
              description={t(isAdmin ? "content_review.not_set_up_description" : "content_review.not_set_up_ask_admin")}
              actions={
                isAdmin
                  ? [{ label: t("content_review.settings.choose"), onClick: () => setSelectedTab("settings") }]
                  : undefined
              }
            />
          ))}
        {activeTab === "history" && <ReviewHistory projectId={projectId} workspaceSlug={workspaceSlug} />}
        {activeTab === "leaderboard" && (
          <Leaderboard
            onOpenSettings={isAdmin ? () => setSelectedTab("settings") : undefined}
            projectId={projectId}
            workspaceSlug={workspaceSlug}
          />
        )}
        {activeTab === "settings" && (
          <ReviewSettings
            linkedInResult={searchParams.get("linkedin")}
            projectId={projectId}
            workspaceSlug={workspaceSlug}
          />
        )}
      </div>
    </div>
  );
});
