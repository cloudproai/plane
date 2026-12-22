/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import useSWR from "swr";
// plane imports
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { Banner } from "@makeplane/propel/components/banner";
import { Loader } from "@plane/blocks/skeleton";
import type { TDisplayConfig } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import type { JSONContent } from "@plane/types";
import { isCommentEmpty, isJSONContentEmpty } from "@plane/utils";
// components
import { DocumentEditor } from "@/components/editor/document/editor";
// hooks
import { useWorkspace } from "@/hooks/store/use-workspace";
import { usePageFilters } from "@/hooks/use-page-filters";
// services
import type { TReviewDraft } from "@/services/content-review.service";
import { ProjectPageService } from "@/services/page";

const projectPageService = new ProjectPageService();

type Props = {
  draft: TReviewDraft;
  projectId: string;
  workspaceSlug: string;
};

/** The linked page, read-only and in the same editor writers use, so it looks as they left it. */
export const ReviewDraftViewer = observer(function ReviewDraftViewer(props: Props) {
  const { draft, projectId, workspaceSlug } = props;
  // hooks
  const { t } = useTranslation();
  const { getWorkspaceBySlug } = useWorkspace();
  const { fontSize, fontStyle } = usePageFilters();
  // the server only answers for pages the reviewer may open, so do not ask for the others
  const isAvailable = draft.status === "available";
  const { data: page, error } = useSWR(
    isAvailable ? `CONTENT_REVIEW_DRAFT_${workspaceSlug}_${projectId}_${draft.page_id}` : null,
    () => projectPageService.fetchById(workspaceSlug, projectId, draft.page_id, false)
  );

  if (!isAvailable)
    return (
      <Banner
        placement="inline"
        variant="warning"
        title={t(draft.status === "private" ? "content_review.draft.private" : "content_review.draft.unavailable")}
      />
    );

  if (!page) {
    if (error) return <Banner placement="inline" variant="danger" title={t("content_review.draft.load_error")} />;
    return (
      <Loader className="space-y-4">
        <Loader.Item width="50%" height="32px" />
        <Loader.Item width="100%" height="18px" />
        <Loader.Item width="90%" height="18px" />
        <Loader.Item width="70%" height="18px" />
      </Loader>
    );
  }

  const displayConfig: TDisplayConfig = { fontSize, fontStyle, wideLayout: true };
  const hasJSON = !isJSONContentEmpty(page.description_json as JSONContent | undefined);
  const content = hasJSON ? page.description_json : page.description_html;

  return (
    <article>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <h2 className="min-w-0 text-h4-semibold break-words text-primary">
          {page.name || t("content_review.draft.untitled")}
        </h2>
        <AnchorButton
          variant="secondary"
          size="sm"
          external
          href={`/${workspaceSlug}/projects/${projectId}/pages/${draft.page_id}`}
          label={t("content_review.open_page")}
        />
      </div>
      {!content || (!hasJSON && isCommentEmpty(page.description_html)) ? (
        <p className="mt-4 text-body-sm-regular text-tertiary">{t("content_review.draft.empty")}</p>
      ) : (
        <DocumentEditor
          // the editor reads its value once, so remount it when the writer has saved a new version
          key={`${draft.page_id}-${page.updated_at}`}
          editable={false}
          id={draft.page_id}
          value={content}
          containerClassName="mt-4 border-none p-0"
          displayConfig={displayConfig}
          projectId={projectId}
          workspaceId={getWorkspaceBySlug(workspaceSlug)?.id ?? ""}
          workspaceSlug={workspaceSlug}
        />
      )}
    </article>
  );
});
