/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// plane imports
import { useTranslation } from "@plane/i18n";
// components
import { NotAuthorizedView } from "@/components/auth-screens/not-authorized-view";
import { ContentReviewRoot } from "@/components/content-review/root";
import { useReviewSettings } from "@/components/content-review/use-review-settings";
import { PageHead } from "@/components/core/page-title";
// hooks
import { useProject } from "@/hooks/store/use-project";
import type { Route } from "./+types/page";

function ProjectReviewPage({ params }: Route.ComponentProps) {
  const { workspaceSlug, projectId } = params;
  // hooks
  const { t } = useTranslation();
  const { getPartialProjectById } = useProject();
  const { settings, isAdmin } = useReviewSettings(workspaceSlug, projectId);
  // derived values
  const projectName = getPartialProjectById(projectId)?.name;

  if (settings && !isAdmin && !settings.can_review) return <NotAuthorizedView className="h-full" />;

  return (
    <>
      <PageHead title={projectName ? `${projectName} - ${t("content_review.title")}` : undefined} />
      {/* keyed, so that unsent reviews never carry over to another project */}
      <ContentReviewRoot key={projectId} projectId={projectId} workspaceSlug={workspaceSlug} />
    </>
  );
}

export default observer(ProjectReviewPage);
