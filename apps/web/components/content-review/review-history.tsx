/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
import useSWRInfinite from "swr/infinite";
// plane imports
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { Banner } from "@makeplane/propel/components/banner";
import { Button } from "@makeplane/propel/components/button";
import { Table, TableBody, TableHeader, TableRow } from "@makeplane/propel/components/table";
import { TableCell, TableHead } from "@makeplane/propel/elements/table";
import { EmptyStateCompact } from "@plane/blocks/empty-state";
import { Loader } from "@plane/blocks/skeleton";
import { useTranslation } from "@plane/i18n";
import { generateWorkItemLink, renderFormattedDate } from "@plane/utils";
// hooks
import { useProject } from "@/hooks/store/use-project";
// services
import type { TReviewHistoryPage } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { ReviewDecisionBadge } from "./past-review";
import { ReviewPerson } from "./review-person";

const contentReviewService = new ContentReviewService();

const formatAverage = (value: number | null) => (value === null ? "–" : (Math.round(value * 10) / 10).toString());

type TReviewTableProps = {
  columns: string[];
  /** One cell per column, in the same order. */
  rows: { key: string; cells: ReactNode[] }[];
  title: string;
};

function ReviewTable(props: TReviewTableProps) {
  const { columns, rows, title } = props;

  return (
    <section className="space-y-2">
      <h2 className="text-body-sm-semibold text-primary">{title}</h2>
      <Table variant="table" aria-label={title}>
        <TableHeader>
          <TableRow>
            {columns.map((column) => (
              <TableHead key={column} variant="table" pinned="none">
                {column}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map(({ key, cells }) => (
            <TableRow key={key}>
              {columns.map((column, index) => (
                <TableCell key={column} variant="table" pinned="none" padding="cell">
                  {cells[index]}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </section>
  );
}

type Props = {
  projectId: string;
  workspaceSlug: string;
};

export const ReviewHistory = observer(function ReviewHistory(props: Props) {
  const { projectId, workspaceSlug } = props;
  // hooks
  const { t } = useTranslation();
  const { getPartialProjectById } = useProject();
  const { data: summary, error: summaryError } = useSWR(`CONTENT_REVIEW_SUMMARY_${workspaceSlug}_${projectId}`, () =>
    contentReviewService.fetchSummary(workspaceSlug, projectId)
  );
  const {
    data: pages,
    error: historyError,
    isValidating,
    size,
    setSize,
  } = useSWRInfinite(
    (_index: number, previous: TReviewHistoryPage | null) =>
      previous && !previous.next_page_results
        ? null
        : ["CONTENT_REVIEW_HISTORY", workspaceSlug, projectId, previous?.next_cursor],
    ([, slug, project, cursor]: [string, string, string, string | undefined]) =>
      contentReviewService.fetchHistory(slug, project, cursor),
    // a new review shifts every page, so they are only right when loaded together
    { revalidateAll: true }
  );
  // derived values
  const projectIdentifier = getPartialProjectById(projectId)?.identifier;

  if (!summary || !pages) {
    if (summaryError || historyError)
      return (
        <div className="px-page-x py-5">
          <Banner placement="inline" variant="danger" title={t("content_review.load_error")} />
        </div>
      );
    return (
      <Loader className="space-y-4 px-page-x py-5">
        <Loader.Item width="60%" height="48px" />
        <Loader.Item width="100%" height="160px" />
        <Loader.Item width="100%" height="160px" />
      </Loader>
    );
  }

  if (summary.reviews === 0)
    return <EmptyStateCompact assetKey="page" assetClassName="size-20" title={t("content_review.history.empty")} />;

  const reviews = pages.flatMap(({ results }) => results);
  const labels = {
    reviews: t("content_review.history.reviews"),
    averageScore: t("content_review.history.average_score"),
    reviewsToApproval: t("content_review.history.reviews_to_approval"),
    approved: t("content_review.history.approved"),
    changesRequested: t("content_review.history.changes_requested"),
    writer: t("content_review.history.writer"),
    reviewer: t("content_review.history.reviewer"),
  };
  const totals = [
    { label: labels.reviews, value: summary.reviews },
    { label: labels.averageScore, value: formatAverage(summary.average_score) },
    { label: labels.reviewsToApproval, value: formatAverage(summary.reviews_to_approval) },
    { label: labels.approved, value: summary.approved },
    { label: labels.changesRequested, value: summary.changes_requested },
  ];

  return (
    <div className="size-full overflow-y-auto">
      <div className="space-y-8 px-page-x py-5">
        <dl className="flex flex-wrap gap-x-10 gap-y-4">
          {totals.map(({ label, value }) => (
            <div key={label} className="flex flex-col-reverse">
              <dt className="text-caption-md-regular text-tertiary">{label}</dt>
              <dd className="text-h4-semibold text-primary tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
        <ReviewTable
          title={t("content_review.history.writers")}
          columns={[
            labels.writer,
            labels.averageScore,
            labels.reviewsToApproval,
            labels.reviews,
            labels.approved,
            labels.changesRequested,
          ]}
          rows={summary.writers.map((row) => ({
            key: row.user_id,
            cells: [
              <ReviewPerson key="writer" userId={row.user_id} />,
              formatAverage(row.average_score),
              formatAverage(row.reviews_to_approval),
              row.reviews,
              row.approved,
              row.changes_requested,
            ],
          }))}
        />
        <ReviewTable
          title={t("content_review.history.reviewers")}
          columns={[labels.reviewer, labels.averageScore, labels.reviews, labels.approved, labels.changesRequested]}
          rows={summary.reviewers.map((row) => ({
            key: row.user_id,
            cells: [
              <ReviewPerson key="reviewer" userId={row.user_id} />,
              formatAverage(row.average_score),
              row.reviews,
              row.approved,
              row.changes_requested,
            ],
          }))}
        />
        <section className="space-y-2">
          <h2 className="text-body-sm-semibold text-primary">{t("content_review.history.all")}</h2>
          <ul className="divide-y divide-subtle rounded-lg border border-subtle">
            {reviews.map((review) => (
              <li key={review.id} className="space-y-2 p-4">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="text-body-xs-semibold text-primary tabular-nums">{review.score}/10</span>
                  <ReviewDecisionBadge decision={review.decision} />
                  <AnchorButton
                    variant="secondary"
                    size="sm"
                    external
                    href={generateWorkItemLink({
                      workspaceSlug,
                      projectId,
                      issueId: review.issue_id,
                      projectIdentifier,
                      sequenceId: review.issue_sequence_id,
                    })}
                    label={`${projectIdentifier}-${review.issue_sequence_id} ${review.issue_name}`}
                  />
                </div>
                {review.feedback && (
                  <p className="text-body-xs-regular break-words whitespace-pre-line text-primary">{review.feedback}</p>
                )}
                <dl className="flex flex-wrap items-center gap-x-4 gap-y-1 text-caption-md-regular text-tertiary">
                  {review.writer_ids.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5">
                      <dt>{labels.writer}</dt>
                      {review.writer_ids.map((userId) => (
                        <dd key={userId} className="text-secondary">
                          <ReviewPerson userId={userId} />
                        </dd>
                      ))}
                    </div>
                  )}
                  <div className="flex items-center gap-1.5">
                    <dt>{labels.reviewer}</dt>
                    <dd className="text-secondary">
                      <ReviewPerson userId={review.reviewer_id} />
                    </dd>
                  </div>
                  <div>{t("content_review.round", { number: review.round })}</div>
                  <div>{renderFormattedDate(review.created_at)}</div>
                </dl>
              </li>
            ))}
          </ul>
          {pages[pages.length - 1]?.next_page_results && (
            <Button
              variant="secondary"
              size="md"
              stretch="auto"
              label={t("common.load_more")}
              loading={isValidating && size > pages.length}
              onClick={() => setSize(size + 1)}
            />
          )}
        </section>
      </div>
    </div>
  );
});
