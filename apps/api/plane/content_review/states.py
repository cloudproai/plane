# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""How reviews work in a project, and which states need one. The work item serializers import this."""

# Python imports
from dataclasses import dataclass

# Third party imports
from crum import get_current_user
from rest_framework.serializers import ValidationError

# Module imports
from plane.app.permissions import ROLE
from plane.db.models import ProjectMember, State, WorkspaceMember

from .models import DEFAULT_APPROVAL_SCORE, ContentReviewSettings

# The steps of a review, with the state names they use until a project admin chooses other states
DEFAULT_STATE_NAMES = {
    "in_review": "in review",
    "ready_to_publish": "ready to publish",
    "changes_requested": "changes requested",
}
# Until an admin chooses, work also needs approval for the state with this name
DEFAULT_PUBLISHED_NAME = "published"


@dataclass(frozen=True)
class ReviewSettings:
    # The state of each review step, None where there is none
    steps: dict
    # The states that only approved work gets. Always includes the state after approval, unless it is empty.
    approval_states: list
    min_approval_score: int
    admins_can_skip_review: bool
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
    else:
        by_name = {}
        for state in states:
            by_name.setdefault(state.name.strip().lower(), state)
        steps = {step: by_name.get(name) for step, name in DEFAULT_STATE_NAMES.items()}
        protected = default_approval_states(states, steps["ready_to_publish"])

    # Work must always be able to enter a review and to come back from it
    protected = [state for state in protected if state not in (steps["in_review"], steps["changes_requested"])]
    after_approval = steps["ready_to_publish"]
    if protected and after_approval and after_approval not in protected:
        protected.insert(0, after_approval)
    return ReviewSettings(
        steps=steps,
        approval_states=protected,
        min_approval_score=saved.min_approval_score if saved else DEFAULT_APPROVAL_SCORE,
        admins_can_skip_review=saved.admins_can_skip_review if saved else True,
        is_saved=saved is not None,
    )


def default_approval_states(states, after_approval):
    published = [state for state in states if state.name.strip().lower() == DEFAULT_PUBLISHED_NAME]
    return list(dict.fromkeys([*([after_approval] if after_approval else []), *published]))


def check_state_change(project_id, new_state, issue=None):
    """
    Refuse to put a work item by hand in a state that needs approval. Work that is already in such a state was
    approved, so it can move on to the others. Without `issue` the work item is new. Approving in a review does
    not come through here.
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
    if issue is not None and issue.state_id in protected_ids:
        return
    if settings.admins_can_skip_review and is_project_admin(user, project_id):
        return
    raise ValidationError(
        {
            "error": f"Only approved work can move to {new_state.name}. Send it for review first.",
            "code": "needs_approval",
        }
    )
