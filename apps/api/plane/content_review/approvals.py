# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""
Which version of a work item was approved. A LinkedIn post that changes afterwards needs a new review. This module only
depends on the models, so that everything else can use it.
"""

# Django imports
from django.db.models import F, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce

# Module imports
from .models import ContentPostDraft, ContentReview, PostAttachment, ReviewDecision


def get_approval(issue_id):
    """The review that approved the work item, or None when its latest review asked for changes."""
    review = ContentReview.objects.filter(issue_id=issue_id).order_by("-created_at").first()
    return review if review and review.decision == ReviewDecision.APPROVED else None


def get_kept_score(reviews):
    """
    The score that work keeps when it comes back after its approval, so that the same piece is never scored twice. None
    when it needs a score. `reviews` are all reviews of the work item, the newest first.
    """
    scored = next((review for review in reviews if not review.is_check), None)
    return scored.score if scored and scored.decision == ReviewDecision.APPROVED else None


def get_draft(issue_id):
    return ContentPostDraft.objects.filter(issue_id=issue_id).first()


def is_changed_since(draft, approval):
    """Whether the post in the editor is another one than the one that was approved."""
    return bool(draft and draft.version and approval and draft.version != approval.post_version)


def get_problem(draft):
    """What the post still needs before LinkedIn would take it, or None."""
    if not draft.text.strip():
        return "text_missing"
    if draft.attachment == PostAttachment.LINK:
        return None if draft.link_url and draft.link_title else "link_missing"
    if draft.attachment and not draft.files:
        return "files_missing"
    return None


def only_approved(issues):
    """The work items whose latest review approved what they have now, with that review as `approval_id`."""
    latest_review = ContentReview.objects.filter(issue_id=OuterRef("pk")).order_by("-created_at")
    draft = ContentPostDraft.objects.filter(issue_id=OuterRef("pk"))
    return (
        issues.annotate(
            approval_id=Subquery(latest_review.values("id")[:1]),
            latest_decision=Subquery(latest_review.values("decision")[:1]),
            approved_version=Subquery(latest_review.values("post_version")[:1]),
            draft_version=Coalesce(Subquery(draft.values("version")[:1]), F("approved_version")),
        )
        .filter(latest_decision=ReviewDecision.APPROVED)
        .filter(Q(draft_version="") | Q(draft_version=F("approved_version")))
    )
