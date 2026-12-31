# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Ranks the writers of a project by the points of their LinkedIn posts and of the leads they sourced."""

# Python imports
from collections import defaultdict
from datetime import timedelta

# Module imports
from plane.db.models import Issue, IssueAssignee

from .approvals import only_approved
from .linkedin_points import DAY_1, DAY_7, NEPAL, earned_points, last_refresh
from .models import ContentLead, ContentPost
from .states import read_review_settings

# How much later than planned a post may be measured before that is worth a note
_ON_TIME = timedelta(hours=2)


def week_of(moment):
    """The Monday of the week in Nepal, wherever the server and the reader are."""
    day = moment.astimezone(NEPAL).date()
    return day - timedelta(days=day.weekday())


def _content_points(posts):
    """The content points of each post of one writer. Only the first posts of a week earn any."""
    points, posts_in_week = {}, defaultdict(int)
    for post in sorted(posts, key=lambda post: (post.published_at, post.created_at)):
        week = week_of(post.published_at)
        posts_in_week[week] += 1
        points[post.id] = post.points if posts_in_week[week] <= post.weekly_limit else 0
    return points


def _is_late(page_post, status):
    """Whether the numbers were read later than for other posts, such as after the connection was down."""
    if status == "final":
        return page_post.day7_read_at - page_post.published_at > DAY_7 + _ON_TIME
    if status == "provisional":
        return page_post.day1_read_at - page_post.published_at > DAY_1 + _ON_TIME
    return False


def _counts(page_post, status):
    """The numbers behind the points. Plane deletes them after a while."""
    if status == "final":
        return page_post.day7_counts
    return page_post.day1_counts if status == "provisional" else None


def _describe_post(post, content_points, refreshed_at):
    impressions, engagement, status = earned_points(post.page_post, refreshed_at)
    return {
        "issue_id": post.issue_id,
        "issue_name": post.issue.name,
        "issue_sequence_id": post.issue.sequence_id,
        "link": post.link,
        "score": post.review.score,
        "published_at": post.published_at,
        "points": content_points,
        # It would have earned points, but the writer had enough posts that week
        "is_over_limit": content_points < post.points,
        "impression_points": impressions,
        "engagement_points": engagement,
        "numbers_status": status,
        "numbers_late": _is_late(post.page_post, status),
        "counts": _counts(post.page_post, status),
    }


def _sum(values):
    """None when nothing was measured yet, which is not the same as 0."""
    known = [value for value in values if value is not None]
    return sum(known) if known else None


def get_leaderboard(project_id):
    """One row per person with at least one linked post or lead, best first. Equal results share a rank."""
    refreshed_at = last_refresh(read_review_settings(project_id))
    posts_by_writer, leads_by_user = defaultdict(list), defaultdict(list)
    for post in (
        ContentPost.objects.filter(project_id=project_id, writer__isnull=False, issue__deleted_at__isnull=True)
        .select_related("issue", "review", "page_post__page")
        .order_by("-published_at", "-created_at")
    ):
        posts_by_writer[post.writer_id].append(post)
    for lead in ContentLead.objects.filter(project_id=project_id, user__isnull=False).order_by("-created_at"):
        leads_by_user[lead.user_id].append(lead)

    rows = []
    for user_id in {*posts_by_writer, *leads_by_user}:
        posts, leads = posts_by_writer[user_id], leads_by_user[user_id]
        content = _content_points(posts)
        described = [_describe_post(post, content[post.id], refreshed_at) for post in posts]
        points = {
            "content": sum(content.values()),
            "impressions": _sum(post["impression_points"] for post in described),
            "engagement": _sum(post["engagement_points"] for post in described),
            "leads": sum(lead.points for lead in leads) if leads else None,
        }
        rows.append(
            {
                "user_id": user_id,
                "points": points,
                "total": sum(value or 0 for value in points.values()),
                "average_score": sum(post.review.score for post in posts) / len(posts) if posts else None,
                "posts": described,
                "leads": [
                    {
                        "id": lead.id,
                        "company": lead.company,
                        "stage": lead.stage,
                        "points": lead.points,
                        "created_at": lead.created_at,
                    }
                    for lead in leads
                ],
            }
        )

    def result(row):
        return (-row["total"], -len(row["leads"]), -(row["average_score"] or 0))

    rows.sort(key=lambda row: (*result(row), str(row["user_id"])))
    for index, row in enumerate(rows):
        is_tied = index > 0 and result(rows[index - 1]) == result(row)
        row["rank"] = rows[index - 1]["rank"] if is_tied else index + 1
    return rows


def get_posts_to_link(project_id):
    """Published work items that would earn points, but still need the link to their LinkedIn post."""
    published = read_review_settings(project_id).published
    if published is None:
        return []
    issues = list(
        only_approved(Issue.issue_objects.filter(project_id=project_id, state_id=published.id))
        .exclude(pk__in=ContentPost.objects.filter(project_id=project_id).values("issue_id"))
        .order_by("sequence_id")
        .values("id", "name", "sequence_id")
    )
    writer_ids = defaultdict(list)
    for assignee in IssueAssignee.objects.filter(issue_id__in=[issue["id"] for issue in issues]).order_by("created_at"):
        writer_ids[assignee.issue_id].append(assignee.assignee_id)
    return [
        {
            "issue_id": issue["id"],
            "issue_name": issue["name"],
            "issue_sequence_id": issue["sequence_id"],
            "writer_ids": writer_ids[issue["id"]],
        }
        for issue in issues
    ]
