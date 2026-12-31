# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""
The hourly look at LinkedIn: read the numbers that are due, find new posts, and connect them to the work items they
belong to. A match is only made when it is clear. Otherwise the work item asks someone to pick its post.
"""

# Python imports
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone as datetime_timezone

# Django imports
from django.db import transaction
from django.utils import timezone

# Third party imports
from crum import impersonate

# Module imports
from plane.db.models import Issue, Page
from plane.utils.exception_logger import log_exception
from plane.utils.host import base_host

from .approvals import only_approved
from .drafts import AVAILABLE, collect_drafts
from .linkedin import get_client, get_connections
from .linkedin_client import LinkedInError
from .linkedin_points import DAY_1, DAY_7, points_for
from .models import ContentPost, ContentPostDraft, ContentReview, LinkedInConnection, LinkedInPage, LinkedInPost
from .posts import create_post, get_only_writer, link_to
from .services import ReviewError, add_link_comment, lock_issue
from .states import read_review_settings

# LinkedIn lets apps keep these numbers and texts for six months. The points stay.
KEEP_NUMBERS = timedelta(days=180)
# Posts from before the project used the page are only stored so that someone can pick them
_LOOK_BACK = timedelta(days=30)
# LinkedIn's addresses have a length limit, and each id is about 35 characters in them
_POSTS_PER_CALL = 20
_MAX_MISSING_READS = 24
# After these, the other pages would fail too
_STOPPING_ERRORS = ("reconnect", "daily_limit", "too_many_calls", "old_version")
_NOTHING = {"impressions": 0, "likes": 0, "comments": 0, "shares": 0}


def sync(project_id):
    """One look at all pages of the project, with every account that is connected."""
    for connection in get_connections(project_id).exclude(access_token=""):
        try:
            _read(connection)
        except Exception as error:
            # The problems of one account are not the problems of the next one
            log_exception(error)
    # Only now, because the same text on the pages of two accounts is a doubt
    connect_posts(project_id)


def _read(connection):
    """What fails is kept for the project's admins, and tried again at the next look."""
    errors = []
    pages = list(LinkedInPage.objects.filter(connection=connection, is_active=True))
    try:
        client = get_client(connection)
        settings = read_review_settings(connection.project_id)
        # The numbers come first, because they are due at a certain time. New posts can wait.
        for step in (_read_due_numbers, _find_posts, _read_due_numbers):
            for page in pages:
                try:
                    step(client, page, settings)
                except LinkedInError as error:
                    if error.code in _STOPPING_ERRORS:
                        raise
                    message = f"{page.name}: {error.message}"
                    if message not in errors:
                        errors.append(message)
    except LinkedInError as error:
        errors.append(error.message)
    LinkedInConnection.objects.filter(pk=connection.pk).update(
        last_error="\n".join(errors), **({} if errors else {"last_synced_at": timezone.now()})
    )


def _find_posts(client, page, _settings):
    now = timezone.now()
    oldest = max(page.tracked_since - _LOOK_BACK, now - KEEP_NUMBERS)
    for found in client.get_posts(page.organization_id):
        published_at = datetime.fromtimestamp(found["published_at"] / 1000, tz=datetime_timezone.utc)
        if published_at < oldest:
            continue
        post, _ = LinkedInPost.objects.update_or_create(
            page=page,
            urn=found["urn"],
            defaults={"text": found["text"], "published_at": published_at},
            create_defaults={
                "project_id": page.project_id,
                "text": found["text"],
                "published_at": published_at,
            },
        )
        # A post that was published from Plane had the date of Plane's clock until now
        ContentPost.objects.filter(page_post=post).exclude(published_at=published_at).update(published_at=published_at)


# Numbers


def _read_due_numbers(client, page, settings):
    now = timezone.now()
    # Only posts that Plane already followed when they were due. For older ones it is too late to measure them at
    # the same age as the others, but when only the connection was down, a late number is better than none.
    waiting = LinkedInPost.objects.filter(page=page, day7_read_at__isnull=True, missing_reads__lt=_MAX_MISSING_READS)
    day7 = waiting.filter(published_at__lte=now - DAY_7, published_at__gte=page.tracked_since - DAY_7)
    day1 = waiting.filter(
        day1_read_at__isnull=True,
        published_at__lte=now - DAY_1,
        published_at__gt=now - DAY_7,
        published_at__gte=page.tracked_since - DAY_1,
    )
    for day, due in (("day7", list(day7)), ("day1", list(day1))):
        by_kind = defaultdict(list)
        for post in due:
            by_kind[post.urn.startswith("urn:li:ugcPost:")].append(post)
        for posts in by_kind.values():
            for start in range(0, len(posts), _POSTS_PER_CALL):
                _read_numbers(client, page, settings, day, posts[start : start + _POSTS_PER_CALL])


def _read_numbers(client, page, settings, day, posts):
    counts = client.get_counts(page.organization_id, [post.urn for post in posts])
    missing = 0
    for post in posts:
        # Not yet final, even if another process was faster
        row = LinkedInPost.objects.filter(pk=post.pk, day7_read_at__isnull=True)
        if post.urn not in counts and (post.day1_counts or _NOTHING)["impressions"]:
            # LinkedIn leaves out posts without any numbers, but this one had some
            row.update(missing_reads=post.missing_reads + 1)
            missing += 1
            continue
        numbers = counts.get(post.urn, _NOTHING)
        impression_points, engagement_points = points_for(numbers, settings)
        row.update(
            **{
                f"{day}_counts": numbers,
                f"{day}_read_at": timezone.now(),
                f"{day}_impression_points": impression_points,
                f"{day}_engagement_points": engagement_points,
            }
        )
    if missing:
        raise LinkedInError("missing", f"LinkedIn sent no numbers for {missing} of its posts")


def delete_old_numbers():
    LinkedInPost.objects.filter(published_at__lt=timezone.now() - KEEP_NUMBERS).exclude(
        text="", day1_counts__isnull=True, day7_counts__isnull=True
    ).update(text="", day1_counts=None, day7_counts=None)


# Matching

# How much of a LinkedIn post has to be in the draft. Between the two, it could be the post or not.
_CLEAR, _SIMILAR = 0.8, 0.5
# Three words in a row are rarely the same by chance, but a post this short can be
_MIN_WORDS = 8


def _phrases(text):
    words = re.findall(r"\w+", (text or "").lower())
    if len(words) < _MIN_WORDS:
        return {tuple(words)} if words else set()
    return {tuple(words[start : start + 3]) for start in range(len(words) - 2)}


def _similarity(draft, post):
    """How much of the post comes from the draft, from 0 to 1. A draft can also have notes and other versions."""
    return len(draft & post) / len(post) if post else 0


def _drafts_of(project_id, issue_ids):
    """What was written for each work item, as phrases: the post in the editor, or else the linked pages."""
    drafts = {
        draft.issue_id: _phrases(draft.text)
        for draft in ContentPostDraft.objects.filter(issue_id__in=issue_ids).exclude(text="")
    }
    page_ids = {
        issue_id: [draft["page_id"] for draft in links["drafts"] if draft["status"] == AVAILABLE]
        for issue_id, links in collect_drafts([pk for pk in issue_ids if pk not in drafts], project_id).items()
    }
    texts = {
        str(pk): text
        for pk, text in Page.objects.filter(pk__in={pk for ids in page_ids.values() for pk in ids}).values_list(
            "id", "description_stripped"
        )
    }
    for issue_id, ids in page_ids.items():
        drafts[issue_id] = set().union(*(_phrases(texts.get(pk)) for pk in ids))
    return drafts


def rank_posts(project_id, issues, approvals):
    """
    For each work item, the LinkedIn posts that nobody uses yet and that came after its approval, with how similar
    they are to its draft. The most similar ones come first, then the newest.
    """
    used = ContentPost.objects.filter(project_id=project_id, page_post__isnull=False).values("page_post_id")
    posts = [
        (post, _phrases(post.text))
        for post in LinkedInPost.objects.filter(
            project_id=project_id, page__is_active=True, published_at__gte=timezone.now() - KEEP_NUMBERS
        ).exclude(pk__in=used)
    ]
    drafts = _drafts_of(project_id, [issue.id for issue in issues])
    return {
        issue.id: sorted(
            (
                (_similarity(drafts[issue.id], phrases), post)
                for post, phrases in posts
                if post.published_at >= approvals[issue.id].created_at
            ),
            key=lambda ranked: (-ranked[0], -ranked[1].published_at.timestamp()),
        )
        for issue in issues
    }


def _get_unconnected(project_id):
    """
    The approved work items without a connected LinkedIn post, and their approvals. Someone may have pasted a link
    already. When it has an id that LinkedIn's numbers use, only the post with that id can be the right one.
    """
    connected = ContentPost.objects.filter(project_id=project_id).exclude(
        page_post__isnull=True, link_key__startswith="activity:"
    )
    issues = list(
        only_approved(Issue.issue_objects.filter(project_id=project_id)).exclude(pk__in=connected.values("issue_id"))
    )
    reviews = ContentReview.objects.in_bulk([issue.approval_id for issue in issues])
    return issues, {issue.id: reviews[issue.approval_id] for issue in issues}


def connect_posts(project_id):
    """Connect each published work item to its LinkedIn post, where there is no doubt about it."""
    _connect_pasted_links(project_id)
    settings = read_review_settings(project_id)
    if settings.published is None:
        return
    # Work that is not published yet cannot be connected, but it can be the reason for a doubt
    issues, approvals = _get_unconnected(project_id)
    ranked = rank_posts(project_id, issues, approvals)
    rivals = defaultdict(set)
    for issue_id, posts in ranked.items():
        for similarity, post in posts:
            if similarity >= _SIMILAR:
                rivals[post.id].add(issue_id)
    # What an admin took apart stays apart
    removed = set(
        ContentPost.all_objects.filter(
            project_id=project_id, deleted_at__isnull=False, page_post__isnull=False
        ).values_list("issue_id", "page_post_id")
    )

    for issue in issues:
        similar = [post for similarity, post in ranked[issue.id] if similarity >= _SIMILAR]
        if (
            issue.state_id == settings.published.id
            and len(similar) == 1
            and ranked[issue.id][0][0] >= _CLEAR
            and rivals[similar[0].id] == {issue.id}
            and (issue.id, similar[0].id) not in removed
        ):
            try:
                actor = similar[0].page.connection.connected_by
                _connect(issue, similar[0], approvals[issue.id], settings, actor)
            except ReviewError:
                # It needs a person: it has no writer or several ones, or someone was faster
                continue
            except Exception as error:
                log_exception(error)


def _connect_pasted_links(project_id):
    """Posts that were linked by hand before Plane found them on the page."""
    waiting = ContentPost.objects.filter(project_id=project_id, page_post__isnull=True).exclude(
        link_key__startswith="activity:"
    )
    if not waiting.exists():
        return
    posts = {
        post.urn.removeprefix("urn:li:").lower(): post
        for post in LinkedInPost.objects.filter(project_id=project_id, content_posts__isnull=True)
    }
    for post in waiting:
        page_post = posts.get(post.link_key)
        if page_post:
            ContentPost.objects.filter(pk=post.pk, page_post__isnull=True).update(
                page_post=page_post, published_at=page_post.published_at
            )


def _connect(issue, page_post, approval, settings, actor):
    slug = issue.workspace.slug
    with transaction.atomic():
        locked = lock_issue(slug, issue.project_id, issue.id)
        if locked.state_id != settings.published.id:
            raise ReviewError("not_published", "This work item is not published any more", 409)
        post = ContentPost.objects.filter(issue=locked).first()
        if post is None:
            create_post(
                issue=locked,
                approval=approval,
                writer_id=get_only_writer(locked),
                settings=settings,
                link=link_to(page_post.urn),
                page_post=page_post,
            )
            if actor:
                with impersonate(actor):
                    add_link_comment(locked, actor, link_to(page_post.urn), slug, base_host(request=None, is_app=True))
        else:
            # Somebody pasted the link, so the work item has it already
            post.page_post, post.published_at = page_post, page_post.published_at
            post.save(update_fields=["page_post", "published_at", "updated_at"])
