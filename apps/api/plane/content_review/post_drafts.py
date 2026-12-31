# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The LinkedIn post that is written in a work item: its text, its attachment, and which version was approved."""

# Python imports
import hashlib
import json
import uuid

# Django imports
from django.db import transaction
from django.utils import timezone

# Module imports
from plane.db.models import FileAsset, Issue
from plane.settings.storage import S3Storage
from plane.utils.path_validator import sanitize_filename

from .approvals import get_approval, get_draft, is_changed_since
from .models import ContentPost, ContentPostDraft, LinkedInPublication, PostAttachment, PublicationStatus
from .post_files import FILE_RULES, check_file, check_size, check_type
from .services import ReviewError, lock_issue
from .states import read_review_settings

# LinkedIn counts at most this many characters in a post
MAX_TEXT = 3000
FILE_TYPE = "CONTENT_POST_FILE"


def get_files(draft):
    """The stored files of the attachment, in their order. A file that was deleted is left out."""
    assets = {
        str(asset.id): asset
        for asset in FileAsset.objects.filter(
            pk__in=[file["asset_id"] for file in draft.files],
            issue_id=draft.issue_id,
            entity_type=FILE_TYPE,
            # Only files that were checked have one
            storage_metadata__has_key="etag",
        )
    }
    return [(assets[file["asset_id"]], file.get("alt_text", "")) for file in draft.files if file["asset_id"] in assets]


def _version(draft):
    """A fingerprint of the post. It is empty while there is nothing to review."""
    files = get_files(draft)
    if not draft.text.strip() and not files and not draft.link_url:
        return ""
    content = [
        draft.text,
        draft.attachment,
        draft.link_url,
        draft.link_title,
        draft.link_description,
        [[str(asset.id), asset.storage_metadata["etag"], alt_text] for asset, alt_text in files],
    ]
    return hashlib.sha256(json.dumps(content).encode()).hexdigest()


def get_lock(issue):
    """Why the post cannot be changed any more, or None. What was published stays as it was."""
    if ContentPost.objects.filter(issue=issue).exists():
        return "published"
    status = (
        LinkedInPublication.objects.filter(issue=issue)
        .exclude(status=PublicationStatus.FAILED)
        .values_list("status", flat=True)
        .first()
    )
    if status:
        return "published" if status == PublicationStatus.PUBLISHED else "publishing"
    published = read_review_settings(issue.project_id).published
    approval = get_approval(issue.id)
    # Work that skipped its review, or that changed after it, can still go back to the reviewers
    is_out = published is not None and issue.state_id == published.id and approval is not None
    return "published" if is_out and not is_changed_since(get_draft(issue.id), approval) else None


def _open_draft(slug, project_id, issue_id):
    """The locked work item and its draft, once it is clear that the draft may change."""
    issue = lock_issue(slug, project_id, issue_id)
    lock = get_lock(issue)
    if lock:
        raise ReviewError(f"post_{lock}", "This post can no longer be changed", 409)
    return issue, get_draft(issue.id) or ContentPostDraft(project_id=project_id, issue=issue)


def save_draft(*, slug, project_id, issue_id, values, base_version):
    """
    Store the post. `base_version` is the version the writer started from: when somebody else saved another one in
    the meantime, nothing is overwritten.
    """
    with transaction.atomic():
        issue, draft = _open_draft(slug, project_id, issue_id)
        if draft.version != base_version:
            raise ReviewError("draft_changed", "Someone else changed this post in the meantime", 409)
        for name, value in values.items():
            setattr(draft, name, value)
        _check_content(draft)
        draft.version = _version(draft)
        draft.save()
    return draft


def _check_content(draft):
    """Keep only what belongs to the chosen attachment."""
    if draft.attachment != PostAttachment.LINK:
        draft.link_url = draft.link_title = draft.link_description = ""
    if draft.attachment == PostAttachment.NONE:
        draft.files = []
        return
    files = [{"asset_id": str(file["asset_id"]), "alt_text": file.get("alt_text", "")} for file in draft.files]
    draft.files = files
    if len({file["asset_id"] for file in files}) < len(files):
        raise ReviewError("invalid_file", "A file is in the post twice", 400)
    if len(files) > FILE_RULES[draft.attachment].max_files:
        raise ReviewError("too_many_files", "LinkedIn does not accept this many files in one post", 400)
    # Only files that were checked for this kind of attachment
    kinds = [asset.attributes.get("kind") for asset, _ in get_files(draft)]
    if len(kinds) < len(files) or any(kind != draft.attachment for kind in kinds):
        raise ReviewError("invalid_file", "One of the files does not belong to this post", 400)


def start_upload(*, request, slug, project_id, issue_id, kind, name, file_type, size):
    """Reserve a place for a file. The browser uploads it straight to the storage, then asks for the check."""
    check_type(kind, file_type)
    check_size(kind, size)
    with transaction.atomic():
        issue, _ = _open_draft(slug, project_id, issue_id)
        asset = create_file(issue, kind, name, file_type, size, request.user)
    upload = S3Storage(request=request).generate_presigned_post(
        object_name=asset.asset.name, file_type=file_type, file_size=size
    )
    if upload is None:
        raise ReviewError("storage_error", "The file storage did not answer. Try again.", 502)
    return asset, upload


def create_file(issue, kind, name, file_type, size, user):
    name = (sanitize_filename(name) or "file")[-200:]
    return FileAsset.objects.create(
        attributes={"name": name, "type": file_type, "size": size, "kind": kind},
        asset=f"{issue.workspace_id}/{uuid.uuid4().hex}-{name}",
        size=size,
        workspace_id=issue.workspace_id,
        project_id=issue.project_id,
        issue=issue,
        created_by=user,
        entity_type=FILE_TYPE,
    )


def get_file(issue_id, asset_id):
    asset = FileAsset.objects.filter(pk=asset_id, issue_id=issue_id, entity_type=FILE_TYPE).first()
    if asset is None:
        raise ReviewError("not_found", "File not found", 404)
    return asset


def finish_upload(asset):
    """Check what was uploaded. A file that LinkedIn would refuse is not kept."""
    if "etag" in (asset.storage_metadata or {}):
        return asset
    try:
        details = check_file(asset, asset.attributes["kind"])
    except ReviewError as error:
        if error.code != "storage_error":
            delete_files([asset])
        raise
    asset.storage_metadata = details
    asset.size = details["size"]
    asset.is_uploaded = True
    asset.save(update_fields=["storage_metadata", "size", "is_uploaded", "updated_at"])
    return asset


def describe_file(asset):
    """What the editor and the preview need to know about a file."""
    details = asset.storage_metadata or {}
    return {
        "asset_id": str(asset.id),
        "name": asset.attributes.get("name", ""),
        "type": asset.attributes.get("type", ""),
        "size": int(asset.size),
        **{key: details.get(key) for key in ("width", "height", "seconds", "pages")},
    }


def delete_files(assets):
    if assets and S3Storage().delete_files([asset.asset.name for asset in assets]):
        FileAsset.all_objects.filter(pk__in=[asset.id for asset in assets]).delete()


def delete_unused_files(older_than):
    """Free the storage of files that were taken out of their post again, or whose upload never ended."""
    files = FileAsset.objects.filter(entity_type=FILE_TYPE, created_at__lt=timezone.now() - older_than)
    used = {
        file["asset_id"]
        for files in ContentPostDraft.objects.filter(issue_id__in=files.values("issue_id")).values_list(
            "files", flat=True
        )
        for file in files
    }
    unused = [asset for asset in files if str(asset.id) not in used]
    # The storage deletes at most 1000 objects in one call
    for start in range(0, len(unused), 500):
        delete_files(unused[start : start + 500])


def describe_draft(draft):
    if draft is None:
        draft = ContentPostDraft()
    files = get_files(draft) if draft.files else []
    return {
        "text": draft.text,
        "attachment": draft.attachment,
        "files": [{**describe_file(asset), "alt_text": alt_text} for asset, alt_text in files],
        "link_url": draft.link_url,
        "link_title": draft.link_title,
        "link_description": draft.link_description,
        "version": draft.version,
    }


def find_issue(slug, project_id, issue_id):
    issue = Issue.objects.filter(pk=issue_id, project_id=project_id, workspace__slug=slug).first()
    if issue is None:
        raise ReviewError("not_found", "Work item not found", 404)
    return issue
