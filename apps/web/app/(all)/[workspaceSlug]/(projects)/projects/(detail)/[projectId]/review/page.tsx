/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// plane imports
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
// components
import { NotAuthorizedView } from "@/components/auth-screens/not-authorized-view";
import { ContentReviewRoot } from "@/components/content-review/root";
import { PageHead } from "@/components/core/page-title";
// hooks
import { useProject } from "@/hooks/store/use-project";
import { useUserPermissions } from "@/hooks/store/user";
import type { Route } from "./+types/page";

function ProjectReviewPage({ params }: Route.ComponentProps) {
  const { workspaceSlug, projectId } = params;
  // hooks
  const { t } = useTranslation();
  const { getPartialProjectById } = useProject();
  const { allowPermissions } = useUserPermissions();
  // derived values
  const projectName = getPartialProjectById(projectId)?.name;
  const isAdmin = allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.PROJECT, workspaceSlug, projectId);

  if (!isAdmin) return <NotAuthorizedView className="h-full" />;

  return (
    <>
      <PageHead title={projectName ? `${projectName} - ${t("content_review.title")}` : undefined} />
      {/* keyed, so that unsent reviews never carry over to another project */}
      <ContentReviewRoot key={projectId} projectId={projectId} workspaceSlug={workspaceSlug} />
    </>
  );
}

export default observer(ProjectReviewPage);
