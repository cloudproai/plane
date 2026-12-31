# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""
Publishing an approved post on a LinkedIn page. It only starts when a person asks for it, and one rule is above all
others: a post is never published twice. So Plane notes what it is about to do before it does it, and when it does not
know whether LinkedIn published a post, it asks a person instead of trying again.
"""

# Python imports
from datetime import timedelta

# Django imports
from django.db import IntegrityError, transaction
from django.utils import timezone

# Third party imports
from botocore.exceptions import BotoCoreError, ClientError
from crum import impersonate

# Module imports
from plane.utils.exception_logger import log_exception
from plane.utils.host import base_host

from .approvals import get_approval, get_draft, get_problem, is_changed_since
from .linkedin import calls_left, get_client, get_usable_pages, has_connected
from .linkedin_client import LinkedInError
from .models import (
    ContentPost,
    ContentReview,
    LinkedInPost,
    LinkedInPublication,
    PostAttachment,
    PublicationStatus,
    ReviewDecision,
)
from .post_drafts import get_files
from .post_files import StoredFile
from .posts import create_post, get_only_writer, link_to
from .services import ReviewError, add_link_comment, lock_issue, move_issue
from .states import read_review_settings

# After these times without a sign of life, whatever was working on a publication is gone. Each part of a file has to
# arrive within a minute or so, and LinkedIn may process a file for five minutes between two looks at it.
_STUCK_AFTER = {
    PublicationStatus.QUEUED: timedelta(minutes=30),
    PublicationStatus.UPLOADING: timedelta(minutes=60),
    PublicationStatus.POSTING: timedelta(minutes=10),
}
_FILE_KINDS = {
    PostAttachment.IMAGES: "images",
    PostAttachment.LINK: "images",
    PostAttachment.VIDEO: "videos",
    PostAttachment.DOCUMENT: "documents",
}


def get_current(issue_id):
    """The latest attempt to publish the work item, or None."""
    return LinkedInPublication.objects.filter(issue_id=issue_id).select_related("page").first()


def _calls_needed(draft):
    """The calls for each file are: start the upload, finish it in case of a video, and look whether it is ready."""
    return 1 + {PostAttachment.VIDEO: 8, PostAttachment.DOCUMENT: 5}.get(draft.attachment, 3 * len(draft.files))


def get_publish_problem(issue, draft):
    """The code of the first reason why this work item cannot be published from Plane now, or None."""
    settings = read_review_settings(issue.project_id)
    approval = get_approval(issue.id)
    ready_ids = {state.id for state in (settings.steps["ready_to_publish"], *settings.approval_states) if state}
    if ContentPost.objects.filter(issue=issue).exists():
        return "already_published"
    if draft is None or not draft.version:
        return "no_post"
    if approval is None:
        return "not_approved"
    if is_changed_since(draft, approval):
        return "changed_after_approval"
    if settings.published is None:
        return "no_published_state"
    if issue.state_id not in ready_ids or issue.state_id == settings.published.id:
        return "not_ready"
    problem = get_problem(draft)
    if problem:
        return problem
    try:
        get_only_writer(issue)
    except ReviewError as error:
        return error.code
    if not has_connected(issue.project_id):
        return "not_connected"
    if not get_usable_pages(issue.project_id).exists():
        return "no_pages"
    return None


def start(*, slug, project_id, issue_id, page_id, post_version, user):
    """Queue the publication. `post_version` is the one the person saw when they confirmed."""
    from .tasks import publish_linkedin_post

    page = get_usable_pages(project_id).select_related("connection").filter(pk=page_id).first()
    if page is None:
        raise ReviewError("invalid_page", "Choose one of the project's LinkedIn pages", 400)
    settle_stuck(LinkedInPublication.objects.filter(issue_id=issue_id))
    with transaction.atomic():
        issue = lock_issue(slug, project_id, issue_id)
        draft = get_draft(issue.id)
        problem = get_publish_problem(issue, draft)
        if problem:
            raise ReviewError(problem, "This post cannot be published now", 409)
        if draft.version != post_version:
            raise ReviewError("draft_changed", "The post is not the one you saw. Check it again.", 409)
        if calls_left(page.connection) < _calls_needed(draft):
            raise ReviewError("daily_limit", "LinkedIn allows no more calls today. Try again tomorrow.", 409)
        try:
            with transaction.atomic():
                publication = LinkedInPublication.objects.create(
                    project_id=project_id,
                    issue=issue,
                    page=page,
                    writer_id=get_only_writer(issue),
                    requested_by=user,
                    post_version=post_version,
                )
        except IntegrityError as error:
            raise ReviewError("already_publishing", "This post is already being published", 409) from error
        transaction.on_commit(lambda: publish_linkedin_post.delay(str(publication.id)))
    return publication


def _advance(publication, before, after, **values):
    """Go on to the next status, unless something else changed it in the meantime."""
    return bool(
        LinkedInPublication.objects.filter(pk=publication.pk, status__in=before).update(
            status=after, updated_at=timezone.now(), **values
        )
    )


def _fail(publication, code, message=""):
    _advance(
        publication,
        [PublicationStatus.QUEUED, PublicationStatus.UPLOADING, PublicationStatus.POSTING],
        PublicationStatus.FAILED,
        error_code=code,
        error_message=message,
    )


def publish(publication_id):
    """The whole publication, in the background. It never runs twice: only a queued one starts."""
    publication = LinkedInPublication.objects.select_related("page__connection", "issue__workspace").get(
        pk=publication_id
    )
    if not _advance(publication, [PublicationStatus.QUEUED], PublicationStatus.UPLOADING):
        return
    try:
        client = get_client(publication.page.connection)
        draft = _check_again(publication)
        content = _upload(client, publication, draft)
        with transaction.atomic():
            # Uploading can take minutes, so look once more at what is about to become public
            lock_issue(publication.issue.workspace.slug, publication.project_id, publication.issue_id)
            _check_again(publication)
            if not _advance(publication, [PublicationStatus.UPLOADING], PublicationStatus.POSTING):
                return
    except (LinkedInError, ReviewError) as error:
        return _fail(publication, error.code, error.message)
    except (BotoCoreError, ClientError) as error:
        log_exception(error)
        return _fail(publication, "storage_error")
    except Exception as error:
        log_exception(error)
        return _fail(publication, "unexpected")

    # "posting" is saved now. If this process ends here, nobody will take it for an attempt that can be repeated.
    try:
        urn = client.create_post(publication.page.organization_id, draft.text, content)
    except LinkedInError as error:
        if not error.may_have_worked:
            return _fail(publication, error.code, error.message)
        _advance(publication, [PublicationStatus.POSTING], PublicationStatus.UNSURE, error_message=error.message)
        return
    except Exception as error:
        log_exception(error)
        _advance(publication, [PublicationStatus.POSTING], PublicationStatus.UNSURE)
        return
    _advance(publication, [PublicationStatus.POSTING, PublicationStatus.UNSURE], PublicationStatus.PUBLISHED, urn=urn)
    # The post is out. If the rest fails, the hourly job does it later.
    finish(publication)


def _check_again(publication):
    """The draft, if it is still the approved one and may still be published."""
    draft = get_draft(publication.issue_id)
    publication.issue.refresh_from_db()
    problem = get_publish_problem(publication.issue, draft)
    if problem:
        raise ReviewError(problem, "", 409)
    if draft.version != publication.post_version:
        raise ReviewError("changed_after_approval", "", 409)
    return draft


def _upload(client, publication, draft):
    """Send the files to LinkedIn. Returns the `content` of the post, or None for a post without attachment."""
    page_id = publication.page.organization_id

    def keep_alive():
        LinkedInPublication.objects.filter(pk=publication.pk).update(updated_at=timezone.now())

    def alive(parts):
        for part in parts:
            keep_alive()
            yield part

    uploaded = []
    for asset, alt_text in get_files(draft):
        file = StoredFile(asset)
        # The files were approved too, and whoever uploaded one could still replace it for a while
        if file.etag != asset.storage_metadata["etag"]:
            raise ReviewError("file_changed", "", 409)
        if draft.attachment == PostAttachment.VIDEO:

            def read(start, length, file=file):
                keep_alive()
                return file.read(start, length)

            urn = client.upload_video(page_id, file.size, read)
        else:
            urn = client.upload_file(_FILE_KINDS[draft.attachment], page_id, file.size, alive(file.parts()))
        uploaded.append((urn, alt_text, asset))
    if uploaded:
        client.wait_until_ready(_FILE_KINDS[draft.attachment], [urn for urn, _, _ in uploaded], keep_alive)

    if draft.attachment == PostAttachment.LINK:
        return {
            "article": {
                "source": draft.link_url,
                "title": draft.link_title,
                "description": draft.link_description,
                **({"thumbnail": uploaded[0][0]} if uploaded else {}),
            }
        }
    if not uploaded:
        return None
    if draft.attachment == PostAttachment.IMAGES:
        images = [{"id": urn, **({"altText": alt_text} if alt_text else {})} for urn, alt_text, _ in uploaded]
        return {"media": images[0]} if len(images) == 1 else {"multiImage": {"images": images}}
    urn, title, asset = uploaded[0]
    # LinkedIn shows the title of a document above it
    return {"media": {"id": urn, "title": title or asset.attributes["name"]}}


def finish(publication):
    """Move the work item to published and connect it to its post. Safe to repeat: it does everything or nothing."""
    try:
        with transaction.atomic(), impersonate(publication.requested_by):
            publication = LinkedInPublication.objects.select_for_update().get(pk=publication.pk)
            if publication.finished_at or not publication.urn:
                return
            slug = publication.workspace.slug
            issue = lock_issue(slug, publication.project_id, publication.issue_id)
            settings = read_review_settings(publication.project_id)
            draft = get_draft(issue.id)
            page_post, _ = LinkedInPost.objects.get_or_create(
                page=publication.page,
                urn=publication.urn,
                defaults={
                    "project_id": publication.project_id,
                    "text": draft.text if draft else "",
                    "published_at": publication.updated_at,
                },
            )
            approval = (
                ContentReview.objects.filter(
                    issue=issue, decision=ReviewDecision.APPROVED, post_version=publication.post_version
                )
                .order_by("-created_at")
                .first()
            )
            link = link_to(publication.urn)
            if approval and not ContentPost.objects.filter(issue=issue).exists():
                create_post(
                    issue=issue,
                    approval=approval,
                    writer_id=publication.writer_id,
                    settings=settings,
                    link=link,
                    page_post=page_post,
                )
            if publication.requested_by:
                origin = base_host(request=None, is_app=True)
                if settings.published and issue.state_id != settings.published.id:
                    move_issue(issue, settings.published, publication.requested_by, slug, origin)
                add_link_comment(issue, publication.requested_by, link, slug, origin)
            publication.finished_at = timezone.now()
            publication.save(update_fields=["finished_at"])
    except Exception as error:
        log_exception(error)


def settle_stuck(publications):
    """Give attempts that stopped halfway, such as at a restart of the server, a status that a person can act on."""
    now = timezone.now()
    for status, limit in _STUCK_AFTER.items():
        stuck = publications.filter(status=status, updated_at__lt=now - limit)
        if status == PublicationStatus.POSTING:
            stuck.update(status=PublicationStatus.UNSURE, updated_at=now)
        else:
            stuck.update(status=PublicationStatus.FAILED, error_code="interrupted", updated_at=now)


def finish_all(project_id):
    for publication in LinkedInPublication.objects.filter(
        project_id=project_id, status=PublicationStatus.PUBLISHED, finished_at__isnull=True
    ).select_related("requested_by"):
        finish(publication)


def resolve(*, slug, project_id, issue_id, is_on_page, user, origin):
    """Someone looked at the page. If the post is there, the work item is published and can be linked to it."""
    with transaction.atomic():
        issue = lock_issue(slug, project_id, issue_id)
        publication = get_current(issue.id)
        if publication is None or publication.status != PublicationStatus.UNSURE:
            raise ReviewError("nothing_to_resolve", "This post does not wait for an answer", 409)
        if not is_on_page:
            publication.status, publication.error_code = PublicationStatus.FAILED, "not_on_page"
        else:
            publication.status, publication.finished_at = PublicationStatus.PUBLISHED, timezone.now()
            published = read_review_settings(project_id).published
            if published and issue.state_id != published.id:
                move_issue(issue, published, user, slug, origin)
        publication.save()
