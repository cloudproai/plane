# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The LinkedIn posts of approved work items. Linking one gives its writer points."""

# Python imports
import re
from urllib.parse import unquote, urlsplit

# Django imports
from django.db import IntegrityError, transaction
from django.utils import timezone

# Module imports
from plane.db.models import IssueActivity, IssueAssignee

from .approvals import get_approval, get_draft, is_changed_since
from .models import ContentPost, LinkedInPost
from .services import ReviewError, lock_issue
from .states import read_review_settings

# The host has to be followed by a slash, so that nothing before it or after it can point to another site
_LINKEDIN_URL = re.compile(r"https?://(?:[a-z0-9-]+\.)*linkedin\.com/[^\s\\]*", re.IGNORECASE)
# LinkedIn has several links for one post, such as /posts/<text>-activity-<id>-<code> and
# /feed/update/urn:li:activity:<id>, but the id in them is the same
_POST_ID = re.compile(r"(activity|share|ugcpost)[:-](\d{15,25})(?!\d)", re.IGNORECASE)


def parse_post_link(text):
    """Return the link and the key of the post it points to. Raises ReviewError for anything but a LinkedIn post."""
    link = text.strip()
    if "://" not in link:
        link = f"https://{link}"
    if not _LINKEDIN_URL.fullmatch(link):
        raise ReviewError("not_linkedin", "Only links to linkedin.com are accepted", 400)
    # Only the path says which post it is. The rest can hold the ids of comments and of other posts.
    matches = _POST_ID.findall(unquote(urlsplit(link).path))
    if not matches:
        raise ReviewError("not_a_post", "This link does not point to a LinkedIn post", 400)
    # The text of the post comes before its id
    kind, post_id = matches[-1]
    return link, f"{kind.lower()}:{post_id}"


def _published_at(issue, approval):
    """
    When the work item first moved to the published state after its approval, so that moving it again does not
    change its week.

    The activity is written in the background, and imports do not write any. The date of completion is the closest
    one then. It is empty when the published state does not complete work.
    """
    moved_at = (
        IssueActivity.objects.filter(
            issue_id=issue.id, field="state", new_identifier=issue.state_id, created_at__gte=approval.created_at
        )
        .order_by("created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    return moved_at or max(issue.completed_at or timezone.now(), approval.created_at)


def link_to(urn):
    return f"https://www.linkedin.com/feed/update/{urn}/"


def _key_of(urn):
    return urn.removeprefix("urn:li:").lower()


def _find_page_post(project_id, link_key):
    """The post on one of the project's pages that has the id of the link. An activity id is not one of them."""
    kind, post_id = link_key.split(":")
    urn = f"urn:li:{'ugcPost' if kind == 'ugcpost' else kind}:{post_id}"
    return LinkedInPost.objects.filter(project_id=project_id, urn=urn).first()


def create_post(*, issue, approval, writer_id, settings, link, page_post=None):
    """Every post of a work item starts here, so that all of them earn points by the same rules."""
    post = ContentPost(
        project_id=issue.project_id,
        issue=issue,
        review=approval,
        writer_id=writer_id,
        # LinkedIn's own date, or else the best one Plane has
        published_at=page_post.published_at if page_post else _published_at(issue, approval),
        points=settings.score_points[approval.score - 1],
        weekly_limit=settings.weekly_limit,
        link=link,
        link_key=_key_of(page_post.urn) if page_post else parse_post_link(link)[1],
        page_post=page_post,
    )
    _store(post)
    return post


def _store(post):
    try:
        # A savepoint, so that the lock on the work item survives the error
        with transaction.atomic():
            post.save()
    except IntegrityError as error:
        raise ReviewError("link_used", "Another work item already uses this LinkedIn post", 409) from error


def get_only_writer(issue):
    writer_ids = list(IssueAssignee.objects.filter(issue=issue).values_list("assignee_id", flat=True).distinct())
    if len(writer_ids) != 1:
        raise ReviewError("needs_one_writer", "Assign the work item to the person who wrote it", 400)
    return writer_ids[0]


def save_post(*, slug, project_id, issue_id, link="", page_post_id=None, is_admin=False):
    """
    Link a published work item to its LinkedIn post, or correct the link. The post comes as a pasted link, or as one
    that Plane found on a page. The points for the review score never change after that.
    """
    page_post = None
    if page_post_id:
        page_post = LinkedInPost.objects.filter(pk=page_post_id, project_id=project_id).first()
        if page_post is None:
            raise ReviewError("not_found", "LinkedIn post not found", 404)
        link = link_to(page_post.urn)
    link, link_key = parse_post_link(link)
    page_post = page_post or _find_page_post(project_id, link_key)
    settings = read_review_settings(project_id)

    with transaction.atomic():
        issue = lock_issue(slug, project_id, issue_id)
        post = ContentPost.objects.filter(issue=issue).select_related("review").first()
        if post is None:
            if settings.published is None or issue.state_id != settings.published.id:
                raise ReviewError("not_published", "This work item is not published yet", 409)
            approval = get_approval(issue.id)
            if approval is None:
                raise ReviewError("not_approved", "Only approved work earns points", 409)
            if is_changed_since(get_draft(issue.id), approval):
                raise ReviewError(
                    "changed_after_approval", "The post changed after it was approved. Send it for review again.", 409
                )
            return create_post(
                issue=issue,
                approval=approval,
                writer_id=get_only_writer(issue),
                settings=settings,
                link=link,
                page_post=page_post,
            )
        if post.page_post_id != (page_post and page_post.id):
            # The numbers of the other post would come with it
            if post.page_post_id and not is_admin:
                raise ReviewError("only_admins", "Only project admins can change a connected post", 403)
            post.page_post = page_post
            post.published_at = page_post.published_at if page_post else _published_at(issue, post.review)
        post.link, post.link_key = link, link_key
        _store(post)
    return post


def remove_post(*, slug, project_id, issue_id):
    """Take the link and its points away. The LinkedIn post can then be linked again."""
    with transaction.atomic():
        issue = lock_issue(slug, project_id, issue_id)
        if not ContentPost.objects.filter(issue=issue).delete():
            raise ReviewError("not_found", "This work item has no LinkedIn post", 404)
