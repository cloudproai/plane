/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Fragment, useState } from "react";
import type { ReactNode } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
// plane imports
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { Badge } from "@makeplane/propel/components/badge";
import { Banner } from "@makeplane/propel/components/banner";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Icon } from "@makeplane/propel/components/icon";
import { Table, TableBody, TableHeader, TableRow } from "@makeplane/propel/components/table";
import { TableCell, TableHead } from "@makeplane/propel/elements/table";
import { ChevronDownOutline, ChevronRightOutline } from "@makeplane/propel/icons";
import { EmptyStateCompact } from "@plane/blocks/empty-state";
import { Loader } from "@plane/blocks/skeleton";
import { useTranslation } from "@plane/i18n";
import { generateWorkItemLink, renderFormattedDate } from "@plane/utils";
// hooks
import { useMember } from "@/hooks/store/use-member";
import { useProject } from "@/hooks/store/use-project";
// services
import type { TLeaderboardCategory, TLeaderboardPost, TLeaderboardRow } from "@/services/content-review.service";
import { ContentReviewService } from "@/services/content-review.service";
// local imports
import { ConnectionWarnings } from "./connection-warnings";
import { formatAverage } from "./review-history";
import { ReviewPerson } from "./review-person";
import { formatHour, useReviewSettings } from "./use-review-settings";

const contentReviewService = new ContentReviewService();

const CATEGORIES: TLeaderboardCategory[] = ["content", "impressions", "engagement", "leads"];

type TWorkItemLinkProps = {
  issueId: string;
  name: string;
  projectId: string;
  sequenceId: number;
  workspaceSlug: string;
};

const WorkItemLink = observer(function WorkItemLink(props: TWorkItemLinkProps) {
  const { issueId, name, projectId, sequenceId, workspaceSlug } = props;
  // hooks
  const { getPartialProjectById } = useProject();
  // derived values
  const projectIdentifier = getPartialProjectById(projectId)?.identifier;

  return (
    // links stay on one line by default, which is too wide for a long title
    <span className="min-w-0 break-words [&_a]:whitespace-normal">
      <AnchorButton
        variant="secondary"
        size="sm"
        external
        href={generateWorkItemLink({ workspaceSlug, projectId, issueId, projectIdentifier, sequenceId })}
        label={`${projectIdentifier}-${sequenceId} ${name}`}
      />
    </span>
  );
});

/** How each point of a post was earned, and whether its numbers can still change. */
function PostPoints({ post }: { post: TLeaderboardPost }) {
  const { t } = useTranslation();
  const { counts, engagement_points: engagementPoints, impression_points: impressionPoints } = post;
  const interactions = counts ? counts.likes + counts.comments + counts.shares : 0;
  const rate = counts?.impressions ? Math.round((interactions * 1000) / counts.impressions) / 10 : 0;

  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-secondary tabular-nums">
      <li>
        {t("content_review.leaderboard.score_points", { score: post.score, count: post.points })}
        {post.is_over_limit && ` (${t("content_review.leaderboard.over_limit")})`}
      </li>
      {impressionPoints !== null && (
        <li>
          {counts
            ? t("content_review.leaderboard.impression_points", {
                impressions: counts.impressions,
                count: impressionPoints,
              })
            : `${t("content_review.leaderboard.impressions")}: ${t("content_review.leaderboard.points", { count: impressionPoints })}`}
        </li>
      )}
      {engagementPoints !== null && (
        <li>
          {counts
            ? t("content_review.leaderboard.engagement_points", { interactions, rate, count: engagementPoints })
            : `${t("content_review.leaderboard.engagement")}: ${t("content_review.leaderboard.points", { count: engagementPoints })}`}
        </li>
      )}
      <li className="text-tertiary">
        {t(`content_review.leaderboard.status_${post.numbers_status}`)}
        {post.numbers_late && ` ${t("content_review.leaderboard.late")}`}
      </li>
    </ul>
  );
}

type TWriterPointsProps = {
  projectId: string;
  row: TLeaderboardRow;
  workspaceSlug: string;
};

/** Where the points of one writer came from. */
function WriterPoints(props: TWriterPointsProps) {
  const { projectId, row, workspaceSlug } = props;
  // hooks
  const { t } = useTranslation();

  return (
    <ul className="divide-y divide-subtle">
      {row.posts.map((post) => (
        <li key={post.link} className="flex gap-4 py-2 text-body-xs-regular">
          <span className="w-20 shrink-0 text-body-xs-semibold text-primary tabular-nums">
            {t("content_review.leaderboard.points", {
              count: post.points + (post.impression_points ?? 0) + (post.engagement_points ?? 0),
            })}
          </span>
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
              {post.issue_id && post.issue_sequence_id !== null && (
                <WorkItemLink
                  issueId={post.issue_id}
                  name={post.issue_name ?? ""}
                  projectId={projectId}
                  sequenceId={post.issue_sequence_id}
                  workspaceSlug={workspaceSlug}
                />
              )}
              <AnchorButton
                variant="secondary"
                size="sm"
                external
                href={post.link}
                label={t("content_review.leaderboard.linkedin_post")}
              />
              <span className="text-tertiary">{renderFormattedDate(new Date(post.published_at))}</span>
              {post.numbers_status === "provisional" && (
                <Badge size="sm" variant="neutral" label={t("content_review.leaderboard.provisional")} />
              )}
            </div>
            <PostPoints post={post} />
          </div>
        </li>
      ))}
      {row.leads.map((lead) => (
        <li key={lead.id} className="flex gap-4 py-2 text-body-xs-regular">
          <span className="w-20 shrink-0 text-body-xs-semibold text-primary tabular-nums">
            {t("content_review.leaderboard.points", { count: lead.points })}
          </span>
          <div className="flex min-w-0 flex-wrap gap-x-4 gap-y-1 text-secondary">
            <span className="break-words text-primary">
              {lead.company
                ? t("content_review.leaderboard.lead", { company: lead.company })
                : t("content_review.leaderboard.lead_without_name")}
            </span>
            <span>{t(`content_review.leaderboard.lead_${lead.stage}`)}</span>
            <span className="text-tertiary">{renderFormattedDate(new Date(lead.created_at))}</span>
          </div>
        </li>
      ))}
    </ul>
  );
}

type Props = {
  /** Only for people who may choose the published state. */
  onOpenSettings?: () => void;
  projectId: string;
  workspaceSlug: string;
};

/** Ranks the writers by the points of their LinkedIn posts. Everyone in the project may see it. */
export const Leaderboard = observer(function Leaderboard(props: Props) {
  const { onOpenSettings, projectId, workspaceSlug } = props;
  // states
  const [openRows, setOpenRows] = useState<string[]>([]);
  // hooks
  const { t } = useTranslation();
  const { getUserDetails } = useMember();
  const { settings, isAdmin } = useReviewSettings(workspaceSlug, projectId);
  const { data: leaderboard, error } = useSWR(
    ["CONTENT_REVIEW_LEADERBOARD", workspaceSlug, projectId],
    ([, slug, project]: [string, string, string]) => contentReviewService.fetchLeaderboard(slug, project)
  );

  if (!leaderboard) {
    if (error)
      return (
        <div className="px-page-x py-5">
          <Banner placement="inline" variant="danger" title={t("content_review.load_error")} />
        </div>
      );
    return (
      <Loader className="space-y-4 px-page-x py-5">
        <Loader.Item width="100%" height="160px" />
      </Loader>
    );
  }

  const { rows, posts_to_link: postsToLink } = leaderboard;

  if (!settings?.published && rows.length === 0)
    return (
      <EmptyStateCompact
        assetKey="state"
        assetClassName="size-20"
        title={t("content_review.leaderboard.not_set_up_title")}
        description={t(
          onOpenSettings
            ? "content_review.leaderboard.not_set_up_description"
            : "content_review.leaderboard.not_set_up_ask_admin"
        )}
        actions={onOpenSettings ? [{ label: t("content_review.settings.choose"), onClick: onOpenSettings }] : undefined}
      />
    );

  const numberColumns: { label: string; value: (row: TLeaderboardRow) => ReactNode }[] = [
    { label: t("content_review.leaderboard.posts"), value: ({ posts }) => posts.length },
    ...CATEGORIES.map((category) => ({
      label: t(`content_review.leaderboard.${category}`),
      value: ({ points }: TLeaderboardRow) => points[category] ?? "–",
    })),
    { label: t("content_review.leaderboard.total"), value: ({ total }) => total },
    {
      label: t("content_review.history.average_score"),
      value: ({ average_score: averageScore }) => formatAverage(averageScore),
    },
  ];
  const hasUnmeasured = rows.some(({ points }) => CATEGORIES.some((category) => points[category] === null));

  const toggleRow = (userId: string) =>
    setOpenRows((current) =>
      current.includes(userId) ? current.filter((openId) => openId !== userId) : [...current, userId]
    );

  return (
    <div className="size-full overflow-y-auto">
      <div className="space-y-8 px-page-x py-5">
        {isAdmin && (
          <ConnectionWarnings onOpenSettings={onOpenSettings} projectId={projectId} workspaceSlug={workspaceSlug} />
        )}
        {rows.length === 0 ? (
          <EmptyStateCompact
            assetKey="page"
            assetClassName="size-20"
            title={t("content_review.leaderboard.empty_title")}
            description={t("content_review.leaderboard.empty_description")}
          />
        ) : (
          <section className="space-y-2">
            <Table variant="table" aria-label={t("content_review.leaderboard.title")}>
              <TableHeader>
                <TableRow>
                  <TableHead variant="table" pinned="none">
                    {t("content_review.leaderboard.rank")}
                  </TableHead>
                  <TableHead variant="table" pinned="none">
                    {t("content_review.history.writer")}
                  </TableHead>
                  {numberColumns.map(({ label }) => (
                    <TableHead key={label} variant="table" pinned="none" align="end">
                      {label}
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((row) => {
                  const isOpen = openRows.includes(row.user_id);
                  const name = getUserDetails(row.user_id)?.display_name || t("unknown_user");

                  return (
                    <Fragment key={row.user_id}>
                      <TableRow>
                        <TableCell variant="table" pinned="none" padding="cell">
                          <span className="tabular-nums">{row.rank}</span>
                        </TableCell>
                        <TableCell variant="table" pinned="none" padding="cell">
                          <span className="flex items-center gap-2">
                            <IconButton
                              variant="ghost"
                              size="sm"
                              icon={<Icon icon={isOpen ? ChevronDownOutline : ChevronRightOutline} />}
                              aria-label={t("content_review.leaderboard.show_posts", { name })}
                              aria-expanded={isOpen}
                              onClick={() => toggleRow(row.user_id)}
                            />
                            <ReviewPerson userId={row.user_id} />
                          </span>
                        </TableCell>
                        {numberColumns.map(({ label, value }) => (
                          <TableCell key={label} variant="table" pinned="none" padding="cell">
                            <span className="block text-right tabular-nums">{value(row)}</span>
                          </TableCell>
                        ))}
                      </TableRow>
                      {isOpen && (
                        <TableRow>
                          <TableCell variant="table" pinned="none" padding="cell" colSpan={numberColumns.length + 2}>
                            <WriterPoints projectId={projectId} row={row} workspaceSlug={workspaceSlug} />
                          </TableCell>
                        </TableRow>
                      )}
                    </Fragment>
                  );
                })}
              </TableBody>
            </Table>
            <p className="text-caption-md-regular text-tertiary">
              {settings && t("content_review.leaderboard.refresh", { time: formatHour(settings.refresh_hour) })}{" "}
              {hasUnmeasured && t("content_review.leaderboard.not_measured")}
            </p>
          </section>
        )}
        {postsToLink.length > 0 && (
          <section className="space-y-2">
            <h2 className="text-body-sm-semibold text-primary">{t("content_review.leaderboard.waiting_title")}</h2>
            <p className="text-body-xs-regular text-secondary">{t("content_review.leaderboard.waiting_description")}</p>
            <ul className="divide-y divide-subtle rounded-lg border border-subtle">
              {postsToLink.map((item) => (
                <li key={item.issue_id} className="flex flex-wrap items-center gap-x-4 gap-y-1 p-3">
                  <WorkItemLink
                    issueId={item.issue_id}
                    name={item.issue_name}
                    projectId={projectId}
                    sequenceId={item.issue_sequence_id}
                    workspaceSlug={workspaceSlug}
                  />
                  {item.writer_ids.map((userId) => (
                    <span key={userId} className="text-body-xs-regular text-secondary">
                      <ReviewPerson userId={userId} />
                    </span>
                  ))}
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
});
