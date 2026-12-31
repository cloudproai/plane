# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work that was approved, changed, and came back: the reviewer checks the changes, and the score stays."""

import pytest

from plane.content_review.models import ContentReview
from plane.db.models import IssueComment

from .test_content_leaderboard_app import add_link, leaderboard, linkedin
from .test_content_post_editor_app import draft_url, save
from .test_content_review_app import (
    APPROVE,
    CHANGES,
    client_for,
    make_issue,
    make_project,
    make_user,
    reviews_url,
    send_url,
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
def writer(workspace, project):
    return make_user(workspace, project)


@pytest.fixture
def issue(project, writer):
    return make_issue(project, state="Writing", writers=[writer])


def send(writer, issue, text):
    """The writer saves the post and sends it. Returns the version that the reviewer sees."""
    client = client_for(writer)
    version = save(client, issue, text=text).data["version"]
    assert client.post(send_url(issue.project, issue)).status_code == 200
    return version


def submit(client, issue, version="", **values):
    """Without a score in `values`, it is a check."""
    body = {"decision": "approved", "feedback": "", "post_version": version, **values}
    return client.post(submit_url(issue.project, issue), body, format="json")


def summary(client, project):
    return client.get(reviews_url(project, "summary/")).data


def in_queue(client, project):
    [item] = client.get(reviews_url(project, "queue/")).data
    return item


@pytest.fixture
def approved(session_client, writer, issue):
    """Approved with 8, but the reviewer also asked for a small change. The writer made it and sent it back."""
    first = send(writer, issue, "Our cloud bil fell by half")
    assert submit(session_client, issue, first, score=8, feedback="Fix the typo").status_code == 201
    return send(writer, issue, "Our cloud bill fell by half")


@pytest.mark.contract
class TestCheckOfChanges:
    def test_the_same_post_is_not_scored_twice(self, session_client, project, writer, issue, approved):
        assert in_queue(session_client, project)["kept_score"] == 8

        response = submit(session_client, issue, approved)

        assert response.status_code == 201
        assert (response.data["score"], response.data["is_check"], response.data["round"]) == (8, True, 1)
        assert state_name(issue) == "Ready to Publish"
        post = client_for(writer).get(draft_url(issue)).data
        assert (post["is_approved"], post["is_changed_since_approval"]) == (True, False)
        # One piece, one score
        data = summary(session_client, project)
        assert (data["reviews"], data["approved"], data["average_score"]) == (1, 1, 8)
        assert (data["writers"][0]["reviews"], data["writers"][0]["average_score"]) == (1, 8)
        assert data["reviewers"][0]["reviews"] == 1
        # But everyone can see that somebody looked
        assert [row["is_check"] for row in session_client.get(reviews_url(project)).data["results"]] == [True, False]
        comment = IssueComment.objects.filter(issue=issue).order_by("-created_at").first()
        assert "Changes checked: Approved | Score stays 8/10" in comment.comment_html

    def test_the_leaderboard_uses_the_score_of_the_approval(self, session_client, project, writer, issue, approved):
        submit(session_client, issue, approved)
        issue.refresh_from_db()
        issue.state = project.project_state.get(name="Published")
        issue.save()
        assert add_link(client_for(writer), issue, linkedin(1)).status_code == 200
        [row] = leaderboard(session_client, project)["rows"]
        assert (row["average_score"], row["posts"][0]["score"]) == (8, 8)

    def test_work_that_went_back_by_hand_keeps_its_score_too(self, session_client, project, create_user):
        """Without a post in the editor, someone moves the work item back to In Review."""
        issue = make_issue(project)
        submit(session_client, issue, score=9)
        issue.refresh_from_db()
        issue.state = project.project_state.get(name="In Review")
        issue.save()
        assert in_queue(session_client, project)["kept_score"] == 9
        assert submit(session_client, issue).data["score"] == 9

    def test_a_check_can_ask_for_more_changes(self, session_client, project, writer, issue, approved):
        assert submit(session_client, issue, approved, decision="changes_requested").status_code == 400
        response = submit(session_client, issue, approved, decision="changes_requested", feedback="One typo left")
        assert response.status_code == 201
        assert state_name(issue) == "Changes Requested"
        # It is not approved now, but the score still stays
        assert client_for(writer).get(draft_url(issue)).data["is_approved"] is False
        version = send(writer, issue, "Our cloud bill fell by half!")
        assert in_queue(session_client, project)["kept_score"] == 8
        assert submit(session_client, issue, version).status_code == 201
        assert summary(session_client, project)["reviews"] == 1

    def test_the_reviewer_can_still_give_a_new_score(self, session_client, project, writer, issue, approved):
        """Such as when the writer replaced the whole post."""
        response = submit(session_client, issue, approved, score=4, decision="changes_requested", feedback="All new?")
        assert (response.data["score"], response.data["is_check"], response.data["round"]) == (4, False, 2)
        # The approval is gone, so the next one needs a score
        version = send(writer, issue, "A third text")
        item = in_queue(session_client, project)
        assert item["kept_score"] is None
        assert submit(session_client, issue, version).data["code"] == "needs_score"
        assert state_name(issue) == "In Review"

    def test_work_that_was_never_approved_needs_a_score(self, session_client, project, writer, issue):
        version = send(writer, issue, "First text")
        assert in_queue(session_client, project)["kept_score"] is None
        response = submit(session_client, issue, version)
        assert (response.status_code, response.data["code"]) == (400, "needs_score")
        assert not ContentReview.objects.exists() and not IssueComment.objects.exists()
        # Work that was sent back is scored again, as before
        submit(session_client, issue, version, **CHANGES)
        version = send(writer, issue, "Second text")
        assert in_queue(session_client, project)["kept_score"] is None
        assert submit(session_client, issue, version, **APPROVE).data["round"] == 2
        assert summary(session_client, project)["average_score"] == 6

    def test_a_higher_lowest_score_does_not_block_the_check(self, session_client, project, issue, approved):
        settings = session_client.get(reviews_url(project, "settings/")).data
        steps = {step: str(settings[step]) for step in ("in_review", "ready_to_publish", "changes_requested")}
        url = reviews_url(project, "settings/")
        assert session_client.put(url, {**steps, "min_approval_score": 9}, format="json").status_code == 200
        assert submit(session_client, issue, approved, score=8).data["code"] == "score_too_low"
        assert submit(session_client, issue, approved).status_code == 201

    def test_a_post_that_changed_during_the_check_is_not_approved(self, session_client, writer, issue, approved):
        save(client_for(writer), issue, text="Something else")
        assert submit(session_client, issue, approved).data["code"] == "post_changed"
