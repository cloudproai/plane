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
from plane.app.serializers import IssueCommentSerializer
from plane.bgtasks.issue_activities_task import issue_activity
from plane.bgtasks.webhook_task import model_activity
from plane.db.models import Issue, IssueAssignee, IssueComment, State
from plane.db.models.state import StateGroup

from .drafts import AVAILABLE, PRIVATE, collect_drafts
from .models import MAX_SCORE, ContentReview, ContentReviewSettings, ReviewDecision

# The steps of a review, with the state names they use until a project admin chooses other states
DEFAULT_STATE_NAMES = {
    "in_review": "in review",
    "ready_to_publish": "ready to publish",
    "changes_requested": "changes requested",
}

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


def find_review_states(project_id):
    """The state of each review step, None where there is none, and whether an admin chose them."""
    states = list(State.objects.filter(project_id=project_id).order_by("sequence"))
    saved = ContentReviewSettings.objects.filter(project_id=project_id).first()
    if saved:
        # A chosen state that was deleted stays empty until an admin picks another one,
        # so that work never moves to a state nobody chose
        by_id = {state.id: state for state in states}
        return {step: by_id.get(getattr(saved, f"{step}_state_id")) for step in DEFAULT_STATE_NAMES}, True

    by_name = {}
    for state in states:
        by_name.setdefault(state.name.strip().lower(), state)
    return {step: by_name.get(name) for step, name in DEFAULT_STATE_NAMES.items()}, False


def get_review_states(project_id):
    """The project's three review states. Raises ReviewError when any of them is missing."""
    states, _ = find_review_states(project_id)
    if None in states.values():
        raise ReviewError("review_not_set_up", "This project does not have a state for every review step", 400)
    return ReviewStates(**states)


def save_review_settings(*, slug, project_id, actor, state_ids):
    """Store which state each review step uses. `state_ids` has one state id per step."""
    if len(set(state_ids.values())) < len(state_ids):
        raise ReviewError("same_state", "Choose a different state for each review step", 400)
    states = State.objects.filter(workspace__slug=slug, project_id=project_id).in_bulk(state_ids.values())
    for step, state_id in state_ids.items():
        if state_id not in states or states[state_id].group not in ALLOWED_GROUPS[step]:
            raise ReviewError("invalid_state", f"This state cannot be used for {step}", 400)

    ContentReviewSettings.objects.update_or_create(
        project_id=project_id,
        defaults={**{f"{step}_state_id": state_id for step, state_id in state_ids.items()}, "updated_by": actor},
    )


def _lock_issue(slug, project_id, issue_id):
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


def _move_issue(issue, state, actor, slug, origin):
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


def _comment_html(score, decision, feedback):
    # Feedback is plain text typed by the reviewer, so it is escaped before it becomes HTML
    paragraphs = "".join(f"<p>{escape(line)}</p>" for line in feedback.splitlines() if line.strip())
    label = ReviewDecision(decision).label
    return f"<p><strong>Review: {score}/{MAX_SCORE} | {label}</strong></p>{paragraphs}"


def _add_comment(issue, actor, comment_html, slug, origin):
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


def submit_review(*, slug, project_id, issue_id, reviewer, score, decision, feedback, origin=None):
    """Save the review, its comment and the new state together, or none of them."""
    states = get_review_states(project_id)
    next_state = states.ready_to_publish if decision == ReviewDecision.APPROVED else states.changes_requested

    with transaction.atomic():
        issue = _lock_issue(slug, project_id, issue_id)
        if issue.state_id != states.in_review.id:
            raise ReviewError("not_in_review", "This work item is no longer in review", 409)

        drafts = collect_drafts([issue.id], project_id, viewer_id=reviewer.id)[issue.id]["drafts"]
        comment = _add_comment(issue, reviewer, _comment_html(score, decision, feedback), slug, origin)
        review = ContentReview.objects.create(
            project_id=issue.project_id,
            workspace_id=issue.workspace_id,
            issue=issue,
            reviewer=reviewer,
            comment=comment,
            score=score,
            decision=decision,
            feedback=feedback,
        )
        review.writers.set(IssueAssignee.objects.filter(issue=issue).values_list("assignee_id", flat=True))
        review.pages.set([draft["page_id"] for draft in drafts if draft["status"] == AVAILABLE])
        _move_issue(issue, next_state, reviewer, slug, origin)

    return review


def send_for_review(*, slug, project_id, issue_id, actor, origin=None):
    """Move a work item to In Review, once it links something the reviewers can open."""
    states = get_review_states(project_id)

    with transaction.atomic():
        issue = _lock_issue(slug, project_id, issue_id)
        if issue.state_id == states.in_review.id:
            raise ReviewError("already_in_review", "This work item is already in review", 409)
        is_closed = issue.state and issue.state.group in (StateGroup.COMPLETED.value, StateGroup.CANCELLED.value)
        # Work sent back for changes can always return, whatever group its state is in
        was_sent_back = issue.state_id == states.changes_requested.id
        if issue.state_id == states.ready_to_publish.id or (is_closed and not was_sent_back):
            raise ReviewError("already_finished", "This work item is already approved or closed", 409)

        # No viewer: a private draft does not count even for its owner, because reviewers cannot open it
        links = collect_drafts([issue.id], project_id)[issue.id]
        statuses = {draft["status"] for draft in links["drafts"]}
        if AVAILABLE not in statuses and not links["external_links"]:
            if PRIVATE in statuses:
                raise ReviewError("draft_private", "The linked draft is private, so reviewers cannot open it", 400)
            raise ReviewError("no_draft", "Link a draft to this work item first", 400)

        _move_issue(issue, states.in_review, actor, slug, origin)

    return issue
