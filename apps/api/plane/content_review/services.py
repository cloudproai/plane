# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import json
from dataclasses import dataclass

# Django imports
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone
from django.utils.html import escape

# Module imports
from plane.app.permissions import ROLE
from plane.app.serializers import IssueCommentSerializer
from plane.bgtasks.issue_activities_task import issue_activity
from plane.bgtasks.webhook_task import model_activity
from plane.db.models import Issue, IssueAssignee, IssueComment, ProjectMember, State
from plane.db.models.state import StateGroup

from .approvals import get_approval, get_draft, get_kept_score, get_problem, is_changed_since
from .drafts import AVAILABLE, PRIVATE, collect_drafts
from .linkedin_points import last_refresh
from .models import MAX_SCORE, ContentPost, ContentReview, ContentReviewSettings, ReviewDecision
from .states import (
    DEFAULT_STATE_NAMES,
    default_approval_states,
    default_published_state,
    is_project_admin,
    read_review_settings,
)

OPEN_GROUPS = (StateGroup.BACKLOG.value, StateGroup.UNSTARTED.value, StateGroup.STARTED.value)
# Work that waits for a review or needs changes is not finished yet. Approved work may be.
ALLOWED_GROUPS = {
    "in_review": OPEN_GROUPS,
    "ready_to_publish": (*OPEN_GROUPS, StateGroup.COMPLETED.value),
    "changes_requested": OPEN_GROUPS,
}


class ReviewError(Exception):
    """A review step that cannot be done. `code` tells clients which message to show."""

    def __init__(self, code, message, status):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class ReviewStates:
    in_review: State
    ready_to_publish: State
    changes_requested: State


@dataclass(frozen=True)
class ReviewAccess:
    """What one person may do with the project's reviews."""

    reviewer_ids: list
    # See the queue, the history and the averages
    can_view: bool
    # Score drafts
    can_review: bool


def _possible_reviewers(project_id):
    """Guests are left out, because they may not see all of the project's work."""
    return ProjectMember.objects.filter(project_id=project_id, is_active=True, role__gte=ROLE.MEMBER.value)


def get_review_access(user, project_id):
    """Only the chosen reviewers may score drafts. Admins can always look, and review while nobody is chosen."""
    chosen = ContentReviewSettings.objects.filter(project_id=project_id, reviewers__isnull=False).values("reviewers")
    # Someone who left the project no longer counts, so a project never ends up without anyone who can review
    reviewer_ids = list(
        _possible_reviewers(project_id)
        .filter(member_id__in=chosen)
        .order_by("created_at")
        .values_list("member_id", flat=True)
    )

    is_admin = is_project_admin(user, project_id)
    can_review = user.id in reviewer_ids if reviewer_ids else is_admin
    return ReviewAccess(reviewer_ids=reviewer_ids, can_view=is_admin or can_review, can_review=can_review)


def get_review_states(project_id):
    """The project's three review states. Raises ReviewError when any of them is missing."""
    settings = read_review_settings(project_id)
    if not settings.is_set_up:
        raise ReviewError("review_not_set_up", "This project does not have a state for every review step", 400)
    return ReviewStates(**settings.steps)


def save_review_settings(*, slug, project_id, actor, values):
    """
    Store how reviews work in this project. `values` comes from ContentReviewSettingsSerializer: it always has the
    state of each step, and whatever else is left out stays as it is.
    """
    step_ids = {step: values[step] for step in DEFAULT_STATE_NAMES}
    reviewer_ids = values.get("reviewer_ids")
    approval_state_ids = values.get("approval_state_ids")

    if len(set(step_ids.values())) < len(step_ids):
        raise ReviewError("same_state", "Choose a different state for each review step", 400)
    all_states = list(State.objects.filter(workspace__slug=slug, project_id=project_id).order_by("sequence"))
    states = {state.id: state for state in all_states}
    for step, state_id in step_ids.items():
        if state_id not in states or states[state_id].group not in ALLOWED_GROUPS[step]:
            raise ReviewError("invalid_state", f"This state cannot be used for {step}", 400)
    for state_id in approval_state_ids or []:
        # Work must be able to enter a review and to come back from it without an approval
        if state_id not in states or state_id in (step_ids["in_review"], step_ids["changes_requested"]):
            raise ReviewError("invalid_state", "Approval cannot be required for this state", 400)

    if "published" in values:
        published = states.get(values["published"])
        # Work that waits for a review or needs changes is not published, and neither is cancelled work
        if (
            published is None
            or published.group not in ALLOWED_GROUPS["ready_to_publish"]
            or published.id in (step_ids["in_review"], step_ids["changes_requested"])
        ):
            raise ReviewError("invalid_state", "This state cannot be used for published", 400)

    if reviewer_ids:
        found = _possible_reviewers(project_id).filter(member_id__in=reviewer_ids).values("member_id").distinct()
        if found.count() < len(set(reviewer_ids)):
            raise ReviewError("invalid_reviewer", "Reviewers must be members or admins of this project", 400)

    optional = (
        "min_approval_score",
        "admins_can_skip_review",
        "score_points",
        "weekly_limit",
        "impression_points",
        "engagement_points",
        "lead_points",
        "refresh_hour",
    )
    fields = {name: values[name] for name in optional if name in values}
    current = read_review_settings(project_id)
    if values.get("refresh_hour", current.refresh_hour) != current.refresh_hour:
        fields["refreshed_before_change"] = last_refresh(current)
    if "published" in values:
        fields["published_state_id"] = values["published"]
    default_published = default_published_state(all_states)
    defaults = {
        **{f"{step}_state_id": state_id for step, state_id in step_ids.items()},
        **fields,
        "updated_by": actor,
    }
    with transaction.atomic():
        saved, is_new = ContentReviewSettings.objects.update_or_create(
            project_id=project_id,
            defaults=defaults,
            create_defaults={"published_state_id": default_published and default_published.id, **defaults},
        )
        if reviewer_ids is not None:
            saved.reviewers.set(reviewer_ids)
        if approval_state_ids is not None:
            saved.approval_states.set(approval_state_ids)
        elif is_new:
            saved.approval_states.set(default_approval_states(all_states, states[step_ids["ready_to_publish"]]))


def lock_issue(slug, project_id, issue_id):
    """Lock the work item, so that a second request waits and then sees the state the first one saved."""
    issue = (
        Issue.objects.select_for_update(of=("self",))
        .filter(
            pk=issue_id,
            project_id=project_id,
            workspace__slug=slug,
            archived_at__isnull=True,
            is_draft=False,
        )
        .first()
    )
    if issue is None:
        raise ReviewError("not_found", "Work item not found", 404)
    return issue


def move_issue(issue, state, actor, slug, origin):
    """Change the work item's state, then record it the way Plane records any other state change."""
    current_instance = json.dumps({"id": issue.id, "state_id": issue.state_id}, cls=DjangoJSONEncoder)
    requested_data = {"state_id": str(state.id)}

    issue.state = state
    issue.save(update_fields=["state", "updated_at", "updated_by"])

    def log_change():
        issue_activity.delay(
            type="issue.activity.updated",
            requested_data=json.dumps(requested_data),
            actor_id=str(actor.id),
            issue_id=str(issue.id),
            project_id=str(issue.project_id),
            current_instance=current_instance,
            epoch=int(timezone.now().timestamp()),
            notification=True,
            origin=origin,
        )
        model_activity.delay(
            model_name="issue",
            model_id=str(issue.id),
            requested_data=requested_data,
            current_instance=current_instance,
            actor_id=str(actor.id),
            slug=slug,
            origin=origin,
        )

    # The review is already saved by then, so a failure to queue the log must not fail the request
    transaction.on_commit(log_change, robust=True)


def _comment_html(score, decision, feedback, is_check):
    # Feedback is plain text typed by the reviewer, so it is escaped before it becomes HTML
    paragraphs = "".join(f"<p>{escape(line)}</p>" for line in feedback.splitlines() if line.strip())
    label = ReviewDecision(decision).label
    if is_check:
        title = f"Changes checked: {label} | Score stays {score}/{MAX_SCORE}"
    else:
        title = f"Review: {score}/{MAX_SCORE} | {label}"
    return f"<p><strong>{title}</strong></p>{paragraphs}"


def add_comment(issue, actor, comment_html, slug, origin):
    comment = IssueComment.objects.create(
        project_id=issue.project_id,
        workspace_id=issue.workspace_id,
        issue=issue,
        actor=actor,
        comment_html=comment_html,
    )

    def log_comment():
        issue_activity.delay(
            type="comment.activity.created",
            requested_data=json.dumps(IssueCommentSerializer(comment).data, cls=DjangoJSONEncoder),
            actor_id=str(actor.id),
            issue_id=str(issue.id),
            project_id=str(issue.project_id),
            current_instance=None,
            epoch=int(timezone.now().timestamp()),
            notification=True,
            origin=origin,
        )
        model_activity.delay(
            model_name="issue_comment",
            model_id=str(comment.id),
            requested_data={"comment_html": comment_html},
            current_instance=None,
            actor_id=str(actor.id),
            slug=slug,
            origin=origin,
        )

    transaction.on_commit(log_comment, robust=True)
    return comment


def add_link_comment(issue, actor, link, slug, origin):
    """Say where the work item was published."""
    link = escape(link)
    html = f'<p>Published on LinkedIn: <a href="{link}" target="_blank" rel="noopener noreferrer">{link}</a></p>'
    return add_comment(issue, actor, html, slug, origin)


def submit_review(*, slug, project_id, issue_id, reviewer, score, decision, feedback, post_version=None, origin=None):
    """
    Save the review, its comment and the new state together, or none of them. `post_version` is the version of the
    LinkedIn post that the reviewer saw, so that nobody approves a post that changed while they were reading it.
    Without a `score`, the reviewer only checked the changes in work that was approved before, and its score stays.
    """
    states = get_review_states(project_id)
    min_score = read_review_settings(project_id).min_approval_score
    is_check = score is None
    if decision == ReviewDecision.APPROVED and not is_check and score < min_score:
        raise ReviewError("score_too_low", f"A draft needs a score of at least {min_score} to be approved", 400)
    next_state = states.ready_to_publish if decision == ReviewDecision.APPROVED else states.changes_requested

    with transaction.atomic():
        issue = lock_issue(slug, project_id, issue_id)
        if issue.state_id != states.in_review.id:
            raise ReviewError("not_in_review", "This work item is no longer in review", 409)
        draft = get_draft(issue.id)
        current_version = draft.version if draft else ""
        if current_version != (post_version or ""):
            raise ReviewError("post_changed", "The LinkedIn post changed while you were reviewing it", 409)
        if is_check:
            score = get_kept_score(ContentReview.objects.filter(issue=issue).order_by("-created_at"))
            if score is None:
                raise ReviewError("needs_score", "This work was not approved before, so it needs a score", 400)

        drafts = collect_drafts([issue.id], project_id, viewer_id=reviewer.id)[issue.id]["drafts"]
        comment = add_comment(issue, reviewer, _comment_html(score, decision, feedback, is_check), slug, origin)
        review = ContentReview.objects.create(
            project_id=issue.project_id,
            workspace_id=issue.workspace_id,
            issue=issue,
            reviewer=reviewer,
            comment=comment,
            score=score,
            is_check=is_check,
            decision=decision,
            feedback=feedback,
            post_version=current_version,
        )
        review.writers.set(IssueAssignee.objects.filter(issue=issue).values_list("assignee_id", flat=True))
        review.pages.set([draft["page_id"] for draft in drafts if draft["status"] == AVAILABLE])
        move_issue(issue, next_state, reviewer, slug, origin)

    return review


def send_for_review(*, slug, project_id, issue_id, actor, origin=None):
    """Move a work item to In Review, once it links something the reviewers can open."""
    states = get_review_states(project_id)

    with transaction.atomic():
        issue = lock_issue(slug, project_id, issue_id)
        if issue.state_id == states.in_review.id:
            raise ReviewError("already_in_review", "This work item is already in review", 409)
        group = issue.state and issue.state.group
        is_closed = group in (StateGroup.COMPLETED.value, StateGroup.CANCELLED.value)
        # Work sent back for changes can always return, whatever group its state is in. So can approved work whose
        # LinkedIn post changed since, as long as it is not on LinkedIn.
        draft = get_draft(issue.id)
        can_return = issue.state_id == states.changes_requested.id or (
            group != StateGroup.CANCELLED.value
            and is_changed_since(draft, get_approval(issue.id))
            and not ContentPost.objects.filter(issue=issue).exists()
        )
        if (issue.state_id == states.ready_to_publish.id or is_closed) and not can_return:
            raise ReviewError("already_finished", "This work item is already approved or closed", 409)

        # No viewer: a private draft does not count even for its owner, because reviewers cannot open it
        links = collect_drafts([issue.id], project_id)[issue.id]
        statuses = {draft["status"] for draft in links["drafts"]}
        has_post = bool(draft and draft.version)
        if not has_post and AVAILABLE not in statuses and not links["external_links"]:
            if PRIVATE in statuses:
                raise ReviewError("draft_private", "The linked draft is private, so reviewers cannot open it", 400)
            raise ReviewError("no_draft", "Write the LinkedIn post or link a draft first", 400)
        if has_post and get_problem(draft):
            raise ReviewError(get_problem(draft), "The LinkedIn post is not complete yet", 400)

        move_issue(issue, states.in_review, actor, slug, origin)

    return issue
