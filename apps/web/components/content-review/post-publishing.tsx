/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
// plane imports
import { Banner } from "@makeplane/propel/components/banner";
import { Button } from "@makeplane/propel/components/button";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { LinearProgress } from "@makeplane/propel/components/linear-progress";
import { RadioGroupField, RadioGroupFieldOption } from "@makeplane/propel/components/radio-group-field";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
// services
import type { TPostDraft } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { PostPreview } from "./post-preview";
import { isPublishing } from "./use-post-draft";

const contentReviewService = new ContentReviewService();

// why there is no button to publish, when somebody can do something about it
const PROBLEMS = ["needs_one_writer", "no_pages", "no_published_state", "not_connected", "not_ready"] as const;
// why LinkedIn or Plane did not publish the post. The other reasons are rare, and get a general text.
const FAILURES = [
  "changed_after_approval",
  "daily_limit",
  "file_changed",
  "file_refused",
  "interrupted",
  "no_permission",
  "not_on_page",
  "not_ready",
  "reconnect",
  "refused",
  "too_many_calls",
  "unavailable",
] as const;

type Props = {
  draft: TPostDraft;
  issueId: string;
  onChange: (draft?: TPostDraft) => Promise<unknown>;
  projectId: string;
  workspaceSlug: string;
};

/** Publishes an approved post on one of the project's pages, and shows how that goes. */
export function PostPublishing(props: Props) {
  const { draft, issueId, onChange, projectId, workspaceSlug } = props;
  // states
  const [isOpen, setIsOpen] = useState(false);
  const [chosenPageId, setChosenPageId] = useState<string | undefined>(undefined);
  const [pending, setPending] = useState<"publish" | "on_page" | "not_on_page" | undefined>(undefined);
  // hooks
  const { t } = useTranslation();
  // derived values
  const { pages, publication, publish_problem: publishProblem } = draft;
  const [onlyPage] = pages;
  // which page is too important to choose one for the person
  const pageId = pages.length === 1 ? onlyPage.id : chosenPageId;
  const isWaiting = draft.is_approved && !draft.is_changed_since_approval && !draft.lock;
  const canPublish = draft.can_publish && isWaiting && !publishProblem;
  const problem = isWaiting && draft.can_publish ? PROBLEMS.find((known) => known === publishProblem) : undefined;
  const hasFailed = publication?.status === "failed" && isWaiting;

  const run = async (action: NonNullable<typeof pending>, request: () => Promise<TPostDraft>) => {
    setPending(action);
    try {
      await onChange(await request());
      setIsOpen(false);
    } catch (error) {
      const code = (error as { code?: string } | undefined)?.code;
      let message = "content_review.publish.error";
      if (code === "daily_limit") message = "content_review.publish.failure.daily_limit";
      if (code === "draft_changed" || code === "changed_after_approval") message = "content_review.publish.changed";
      setToast({ type: "error", title: t("common.error.label"), message: t(message) });
      await onChange();
    } finally {
      setPending(undefined);
    }
  };

  const handlePublish = () => {
    if (!pageId) return;
    void run("publish", () =>
      contentReviewService.publishPost(workspaceSlug, projectId, issueId, { page_id: pageId, version: draft.version })
    );
  };

  const handleResolve = (isOnPage: boolean) =>
    run(isOnPage ? "on_page" : "not_on_page", () =>
      contentReviewService.resolvePublication(workspaceSlug, projectId, issueId, isOnPage)
    );

  if (isPublishing(draft) && publication)
    return (
      <div role="status" className="space-y-1.5">
        <p className="text-body-xs-regular text-secondary">
          {t(
            `content_review.publish.status_${publication.status as "queued" | "uploading" | "posting" | "published"}`,
            {
              page: publication.page_name,
            }
          )}
        </p>
        <LinearProgress
          aria-label={t("content_review.publish.in_progress")}
          size="sm"
          variant="brand"
          value={0}
          indeterminate
        />
      </div>
    );

  if (publication?.status === "unsure")
    return (
      <Banner
        placement="inline"
        variant="warning"
        title={t("content_review.publish.unsure", { page: publication.page_name })}
        description={t(draft.can_publish ? "content_review.publish.unsure_ask" : "content_review.publish.unsure_wait")}
        actions={
          draft.can_publish ? (
            <>
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                label={t("content_review.publish.is_on_page")}
                onClick={() => handleResolve(true)}
                loading={pending === "on_page"}
                disabled={!!pending}
              />
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                label={t("content_review.publish.is_not_on_page")}
                onClick={() => handleResolve(false)}
                loading={pending === "not_on_page"}
                disabled={!!pending}
              />
            </>
          ) : undefined
        }
      />
    );

  const failure = FAILURES.find((known) => known === publication?.error_code) ?? "unknown";

  return (
    <>
      {hasFailed && (
        <Banner
          placement="inline"
          variant="danger"
          title={t("content_review.publish.failed", { page: publication?.page_name ?? "" })}
          description={
            <span className="break-words">
              {t(`content_review.publish.failure.${failure}`)}
              {(failure === "refused" || failure === "file_refused") &&
                publication?.error_message &&
                ` ${t("content_review.publish.linkedin_says", { message: publication.error_message })}`}
            </span>
          }
        />
      )}
      {problem && (
        <p className="text-caption-md-regular text-tertiary">{t(`content_review.publish.problem.${problem}`)}</p>
      )}
      {canPublish && (
        <div>
          <Button
            variant="primary"
            size="sm"
            stretch="auto"
            label={t(hasFailed ? "content_review.publish.try_again" : "content_review.publish.button")}
            onClick={() => setIsOpen(true)}
          />
        </div>
      )}
      <Dialog open={isOpen} onOpenChange={(open) => !pending && setIsOpen(open)}>
        <DialogContent size="lg">
          <DialogMain>
            <DialogHeader>
              <DialogHeading>
                <DialogTitle>{t("content_review.publish.button")}</DialogTitle>
              </DialogHeading>
            </DialogHeader>
            <DialogBody>
              <div className="space-y-4">
                {pages.length === 1 ? (
                  <p className="text-body-sm-regular text-primary">
                    {t("content_review.publish.on_page", { page: onlyPage.name })}
                  </p>
                ) : (
                  <RadioGroupField<string>
                    name="linkedin_page"
                    size="lg"
                    density="compact"
                    label={t("content_review.publish.choose_page")}
                    value={pageId ?? ""}
                    onValueChange={setChosenPageId}
                    disabled={!!pending}
                  >
                    {pages.map(({ id, name }) => (
                      <RadioGroupFieldOption key={id} value={id} label={name} />
                    ))}
                  </RadioGroupField>
                )}
                <PostPreview issueId={issueId} post={draft} projectId={projectId} workspaceSlug={workspaceSlug} />
                <p className="text-body-xs-regular text-secondary">{t("content_review.publish.warning")}</p>
              </div>
            </DialogBody>
          </DialogMain>
          <DialogActions>
            <Button
              variant="secondary"
              size="md"
              stretch="auto"
              label={t("common.cancel")}
              onClick={() => setIsOpen(false)}
              disabled={!!pending}
            />
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              label={t("content_review.publish.confirm")}
              onClick={handlePublish}
              disabled={!pageId}
              loading={pending === "publish"}
            />
          </DialogActions>
        </DialogContent>
      </Dialog>
    </>
  );
}
