# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""How reviews work in a project, and which states need one. The work item serializers import this."""

# Python imports
from dataclasses import dataclass
from datetime import datetime

# Third party imports
from crum import get_current_user
from rest_framework.serializers import ValidationError

# Module imports
from plane.app.permissions import ROLE
from plane.db.models import ProjectMember, State, WorkspaceMember

from .approvals import get_approval, get_draft, is_changed_since
from .models import (
    DEFAULT_APPROVAL_SCORE,
    DEFAULT_REFRESH_HOUR,
    DEFAULT_WEEKLY_LIMIT,
    ContentReviewSettings,
    default_engagement_points,
    default_impression_points,
    default_lead_points,
    default_score_points,
)

# The steps of a review, with the state names they use until a project admin chooses other states
DEFAULT_STATE_NAMES = {
    "in_review": "in review",
    "ready_to_publish": "ready to publish",
    "changes_requested": "changes requested",
}
# Until an admin chooses, this is the published state, and work also needs approval for it
DEFAULT_PUBLISHED_NAME = "published"


@dataclass(frozen=True)
class ReviewSettings:
    # The state of each review step, None where there is none
    steps: dict
    # The states that only approved work gets. Always includes the state after approval, unless it is empty.
    approval_states: list
    min_approval_score: int
    admins_can_skip_review: bool
    # The state of work that is on LinkedIn, None where there is none
    published: State | None
    # The points for each score, from 1 to 10
    score_points: list
    # How many posts of one writer earn points in a week
    weekly_limit: int
    # The points for each level of impressions and of engagement
    impression_points: list
    engagement_points: list
    # The points of a lead with a booked call, and with a held one
    lead_points: list
    # When the leaderboard gets its new numbers each day, as a full hour in Nepal
    refresh_hour: int
    # The last refresh before an admin chose another hour
    refreshed_before_change: datetime | None
    # Whether an admin chose the settings
    is_saved: bool

    @property
    def is_set_up(self):
        """While a step has no state, nobody can review."""
        return None not in self.steps.values()


def is_project_admin(user, project_id):
    """The same rule as `allow_permission`: a workspace admin counts as an admin of the projects they are in."""
    membership = ProjectMember.objects.filter(project_id=project_id, member=user, is_active=True).first()
    return membership is not None and (
        membership.role == ROLE.ADMIN.value
        or WorkspaceMember.objects.filter(
            workspace_id=membership.workspace_id, member=user, role=ROLE.ADMIN.value, is_active=True
        ).exists()
    )


def read_review_settings(project_id):
    """What the project's admins chose, or else the defaults."""
    states = list(State.objects.filter(project_id=project_id).order_by("sequence"))
    saved = ContentReviewSettings.objects.filter(project_id=project_id).first()
    if saved:
        # A chosen state that was deleted stays empty until an admin picks another one,
        # so that work never moves to a state nobody chose
        by_id = {state.id: state for state in states}
        steps = {step: by_id.get(getattr(saved, f"{step}_state_id")) for step in DEFAULT_STATE_NAMES}
        chosen = set(saved.approval_states.values_list("id", flat=True))
        protected = [state for state in states if state.id in chosen]
        published = by_id.get(saved.published_state_id)
    else:
        by_name = {}
        for state in states:
            by_name.setdefault(state.name.strip().lower(), state)
        steps = {step: by_name.get(name) for step, name in DEFAULT_STATE_NAMES.items()}
        protected = default_approval_states(states, steps["ready_to_publish"])
        published = default_published_state(states)

    # Work must always be able to enter a review and to come back from it
    protected = [state for state in protected if state not in (steps["in_review"], steps["changes_requested"])]
    if published in (steps["in_review"], steps["changes_requested"]):
        published = None
    after_approval = steps["ready_to_publish"]
    if protected and after_approval and after_approval not in protected:
        protected.insert(0, after_approval)
    return ReviewSettings(
        steps=steps,
        approval_states=protected,
        min_approval_score=saved.min_approval_score if saved else DEFAULT_APPROVAL_SCORE,
        admins_can_skip_review=saved.admins_can_skip_review if saved else True,
        published=published,
        score_points=saved.score_points if saved else default_score_points(),
        weekly_limit=saved.weekly_limit if saved else DEFAULT_WEEKLY_LIMIT,
        impression_points=saved.impression_points if saved else default_impression_points(),
        engagement_points=saved.engagement_points if saved else default_engagement_points(),
        lead_points=saved.lead_points if saved else default_lead_points(),
        refresh_hour=saved.refresh_hour if saved else DEFAULT_REFRESH_HOUR,
        refreshed_before_change=saved.refreshed_before_change if saved else None,
        is_saved=saved is not None,
    )


def default_published_state(states):
    return next((state for state in states if state.name.strip().lower() == DEFAULT_PUBLISHED_NAME), None)


def default_approval_states(states, after_approval):
    published = [state for state in states if state.name.strip().lower() == DEFAULT_PUBLISHED_NAME]
    return list(dict.fromkeys([*([after_approval] if after_approval else []), *published]))


def check_state_change(project_id, new_state, issue=None):
    """
    Refuse to put a work item by hand in a state that needs approval. Work that is already in such a state was
    approved, so it can move on to the others, unless its LinkedIn post changed since. Without `issue` the work item
    is new. Approving in a review does not come through here.
    """
    if new_state is None or (issue is not None and issue.state_id == new_state.id):
        return
    # Background jobs have no user
    user = get_current_user()
    if user is None or not user.is_authenticated:
        return
    settings = read_review_settings(project_id)
    protected_ids = {state.id for state in settings.approval_states}
    # While nobody can review there is no other way to get work approved
    if not settings.is_set_up or new_state.id not in protected_ids:
        return
    is_changed = False
    if issue is not None and issue.state_id in protected_ids:
        is_changed = is_changed_since(get_draft(issue.id), get_approval(issue.id))
        if not is_changed:
            return
    if settings.admins_can_skip_review and is_project_admin(user, project_id):
        return
    if is_changed:
        raise ValidationError(
            {
                "error": "The LinkedIn post changed after it was approved. Send it for review again.",
                "code": "changed_after_approval",
            }
        )
    raise ValidationError(
        {
            "error": f"Only approved work can move to {new_state.name}. Send it for review first.",
            "code": "needs_approval",
        }
    )
