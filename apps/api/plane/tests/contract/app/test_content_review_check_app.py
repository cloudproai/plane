# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work that was approved, changed, and came back: the reviewer checks the changes, and the score stays."""

import pytest

from plane.content_review.models import ContentReview
from plane.db.models import IssueComment, State

from .test_content_review_app import (
    APPROVE,
    CHANGES,
    make_issue,
    make_project,
    make_user,
    reviews_url,
    state_name,
    submit_url,
)


@pytest.fixture(autouse=True)
def _no_background_tasks(mock_celery):
    yield mock_celery


@pytest.fixture
def project(db, workspace, create_user):
    return make_project(workspace, create_user, "CK")


@pytest.fixture
def issue(workspace, project):
    return make_issue(project, writers=[make_user(workspace, project)])


def submit(client, issue, **values):
    """Without a score in `values`, it is a check."""
    body = {"decision": "approved", "feedback": "", **values}
    return client.post(submit_url(issue.project, issue), body, format="json")


def move_back(issue):
    """The writer made the change, and the work item goes back to In Review."""
    issue.refresh_from_db()
    issue.state = State.objects.get(project=issue.project, name="In Review")
    issue.save()


def summary(client, project):
    return client.get(reviews_url(project, "summary/")).data


def in_queue(client, project):
    [item] = client.get(reviews_url(project, "queue/")).data
    return item


@pytest.fixture
def approved(session_client, issue):
    """Approved with 8, but the reviewer also asked for a small change. The writer made it, and it came back."""
    assert submit(session_client, issue, score=8, feedback="Fix the typo").status_code == 201
    move_back(issue)
    return issue


@pytest.mark.contract
class TestCheckOfChanges:
    def test_the_same_piece_is_not_scored_twice(self, session_client, project, approved):
        assert in_queue(session_client, project)["kept_score"] == 8

        response = submit(session_client, approved)

        assert response.status_code == 201
        assert (response.data["score"], response.data["is_check"], response.data["round"]) == (8, True, 1)
        assert state_name(approved) == "Ready to Publish"
        # One piece, one score
        data = summary(session_client, project)
        assert (data["reviews"], data["approved"], data["average_score"]) == (1, 1, 8)
        assert (data["writers"][0]["reviews"], data["writers"][0]["average_score"]) == (1, 8)
        assert data["reviewers"][0]["reviews"] == 1
        # But everyone can see that somebody looked
        assert [row["is_check"] for row in session_client.get(reviews_url(project)).data["results"]] == [True, False]
        comment = IssueComment.objects.filter(issue=approved).order_by("-created_at").first()
        assert "Changes checked: Approved | Score stays 8/10" in comment.comment_html

    def test_a_check_can_ask_for_more_changes(self, session_client, project, approved):
        assert submit(session_client, approved, decision="changes_requested").status_code == 400
        response = submit(session_client, approved, decision="changes_requested", feedback="One typo left")
        assert response.status_code == 201
        assert state_name(approved) == "Changes Requested"
        # The score still stays
        move_back(approved)
        assert in_queue(session_client, project)["kept_score"] == 8
        assert submit(session_client, approved).status_code == 201
        assert summary(session_client, project)["reviews"] == 1

    def test_the_reviewer_can_still_give_a_new_score(self, session_client, project, approved):
        """Such as when the writer replaced the whole piece."""
        response = submit(session_client, approved, score=4, decision="changes_requested", feedback="All new?")
        assert (response.data["score"], response.data["is_check"], response.data["round"]) == (4, False, 2)
        # The approval is gone, so the next one needs a score
        move_back(approved)
        assert in_queue(session_client, project)["kept_score"] is None
        assert submit(session_client, approved).data["code"] == "needs_score"
        assert state_name(approved) == "In Review"

    def test_work_that_was_never_approved_needs_a_score(self, session_client, project, issue):
        assert in_queue(session_client, project)["kept_score"] is None
        response = submit(session_client, issue)
        assert (response.status_code, response.data["code"]) == (400, "needs_score")
        assert not ContentReview.objects.exists() and not IssueComment.objects.exists()
        # Work that was sent back is scored again, as before
        submit(session_client, issue, **CHANGES)
        move_back(issue)
        assert in_queue(session_client, project)["kept_score"] is None
        assert submit(session_client, issue, **APPROVE).data["round"] == 2
        assert summary(session_client, project)["average_score"] == 6

    def test_a_higher_lowest_score_does_not_block_the_check(self, session_client, project, approved):
        settings = session_client.get(reviews_url(project, "settings/")).data
        steps = {step: str(settings[step]) for step in ("in_review", "ready_to_publish", "changes_requested")}
        url = reviews_url(project, "settings/")
        assert session_client.put(url, {**steps, "min_approval_score": 9}, format="json").status_code == 200
        assert submit(session_client, approved, score=8).data["code"] == "score_too_low"
        assert submit(session_client, approved).status_code == 201
