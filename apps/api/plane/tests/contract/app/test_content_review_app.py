# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Content review: project admins score a draft, and the work item moves on with it."""

from unittest.mock import patch
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from plane.content_review.models import ContentReview, ContentReviewSettings
from plane.db.models import (
    Issue,
    IssueAssignee,
    IssueComment,
    IssueLink,
    Page,
    Project,
    ProjectMember,
    ProjectPage,
    State,
    User,
    WorkspaceMember,
)

STATES = {
    "Writing": "started",
    "In Review": "started",
    "Changes Requested": "started",
    "Ready to Publish": "started",
    "Published": "completed",
    "Cancelled": "cancelled",
}


@pytest.fixture(autouse=True)
def _no_background_tasks(mock_celery):
    yield


def make_project(workspace, admin, identifier, states=STATES):
    project = Project.objects.create(name=f"Content {identifier}", identifier=identifier, workspace=workspace)
    ProjectMember.objects.create(project=project, member=admin, workspace=workspace, role=20)
    for name, group in states.items():
        State.objects.create(name=name, group=group, color="#000000", project=project, default=name == "Writing")
    return project


@pytest.fixture
def project(db, workspace, create_user):
    return make_project(workspace, create_user, "CR")


def make_user(workspace, project=None, role=15, workspace_role=15):
    unique = uuid4().hex[:8]
    user = User.objects.create(email=f"u-{unique}@plane.so", username=f"u_{unique}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=workspace_role)
    if project:
        ProjectMember.objects.create(project=project, member=user, workspace=workspace, role=role)
    return user


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_issue(project, state="In Review", writers=(), **fields):
    issue = Issue.objects.create(
        project=project, name="Blog", state=State.objects.get(project=project, name=state), **fields
    )
    for writer in writers:
        IssueAssignee.objects.create(issue=issue, assignee=writer, project=project)
    return issue


def make_page(project, owner, access=Page.PUBLIC_ACCESS, name="Draft", **fields):
    page = Page.objects.create(workspace=project.workspace, owned_by=owner, access=access, name=name, **fields)
    ProjectPage.objects.create(workspace=project.workspace, project=project, page=page)
    return page


def page_url(project, page, host="https://plane.example.com"):
    return f"{host}/{project.workspace.slug}/projects/{project.id}/pages/{page.id}"


def link(issue, url, title=""):
    return IssueLink.objects.create(issue=issue, project=issue.project, url=url, title=title)


def reviews_url(project, suffix=""):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/content-reviews/{suffix}"


def submit_url(project, issue):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/issues/{issue.id}/content-review/"


def send_url(project, issue):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/issues/{issue.id}/send-for-review/"


def state_ids(project, in_review, ready_to_publish, changes_requested):
    ids = {state.name: str(state.id) for state in State.objects.filter(project=project)}
    return {
        "in_review": ids[in_review],
        "ready_to_publish": ids[ready_to_publish],
        "changes_requested": ids[changes_requested],
    }


def read_settings(client, project):
    response = client.get(reviews_url(project, "settings/"))
    assert response.status_code == 200
    return {key: value if isinstance(value, bool) else value and str(value) for key, value in response.data.items()}


APPROVE = {"score": 8, "decision": "approved", "feedback": "Good hook"}
CHANGES = {"score": 4, "decision": "changes_requested", "feedback": "Add a real example"}


def state_name(issue):
    return Issue.objects.get(pk=issue.pk).state.name


@pytest.mark.contract
class TestReviewPermissions:
    @pytest.mark.parametrize("role", [15, 5])
    def test_members_and_guests_are_refused(self, workspace, project, role):
        client = client_for(make_user(workspace, project, role=role))
        issue = make_issue(project)

        for suffix in ("", "queue/", "summary/"):
            assert client.get(reviews_url(project, suffix)).status_code == 403
        assert client.post(submit_url(project, issue), APPROVE, format="json").status_code == 403
        assert state_name(issue) == "In Review"
        assert ContentReview.objects.count() == 0

    def test_workspace_admin_must_belong_to_the_project(self, workspace, project):
        issue = make_issue(project)
        outsider = client_for(make_user(workspace, workspace_role=20))
        insider = client_for(make_user(workspace, project, role=15, workspace_role=20))

        assert outsider.get(reviews_url(project, "queue/")).status_code == 403
        assert outsider.post(submit_url(project, issue), APPROVE, format="json").status_code == 403
        assert insider.get(reviews_url(project, "queue/")).status_code == 200
        assert insider.post(submit_url(project, issue), APPROVE, format="json").status_code == 201

    def test_anonymous_is_refused(self, project):
        assert APIClient().get(reviews_url(project, "queue/")).status_code in (401, 403)

    def test_reviews_cannot_be_changed_or_deleted(self, session_client, project):
        for method in (session_client.put, session_client.patch, session_client.delete):
            assert method(reviews_url(project), {}, format="json").status_code == 405


@pytest.mark.contract
class TestSubmitReview:
    @pytest.mark.parametrize("body,state", [(APPROVE, "Ready to Publish"), (CHANGES, "Changes Requested")])
    def test_review_comment_and_state_are_saved(
        self, session_client, workspace, project, create_user, body, state, django_capture_on_commit_callbacks
    ):
        writer = make_user(workspace, project)
        issue = make_issue(project, writers=[writer])
        page = make_page(project, writer)
        link(issue, page_url(project, page))

        with (
            patch("plane.content_review.services.issue_activity.delay") as activity,
            patch("plane.content_review.services.model_activity.delay") as webhook,
            django_capture_on_commit_callbacks(execute=True),
        ):
            response = session_client.post(submit_url(project, issue), body, format="json")

        assert response.status_code == 201
        assert state_name(issue) == response.data["state_name"] == state
        review = ContentReview.objects.get()
        assert (review.score, review.decision, review.feedback) == (body["score"], body["decision"], body["feedback"])
        assert review.reviewer == create_user
        assert list(review.writers.all()) == [writer]
        assert list(review.pages.all()) == [page]
        comment = IssueComment.objects.get(issue=issue)
        assert review.comment == comment
        assert comment.actor == create_user
        assert f"{body['score']}/10" in comment.comment_html and body["feedback"] in comment.comment_html
        # Both changes reach the activity feed, notifications and webhooks
        assert [call.kwargs["type"] for call in activity.call_args_list] == [
            "comment.activity.created",
            "issue.activity.updated",
        ]
        assert [call.kwargs["model_name"] for call in webhook.call_args_list] == ["issue_comment", "issue"]

    @pytest.mark.parametrize(
        "body",
        [
            {"score": 4, "decision": "approved", "feedback": "ok"},
            {"score": 0, "decision": "changes_requested", "feedback": "x"},
            {"score": 11, "decision": "approved"},
            {"score": 6.5, "decision": "approved"},
            {"decision": "approved"},
            {"score": 7},
            {"score": 7, "decision": "published"},
            {"score": 4, "decision": "changes_requested"},
            {"score": 4, "decision": "changes_requested", "feedback": "   \n "},
        ],
    )
    def test_invalid_reviews_are_refused(self, session_client, project, body):
        issue = make_issue(project)

        assert session_client.post(submit_url(project, issue), body, format="json").status_code == 400
        assert state_name(issue) == "In Review"
        assert ContentReview.objects.count() == IssueComment.objects.count() == 0

    def test_lowest_approval_needs_no_feedback(self, session_client, project):
        issue = make_issue(project)
        body = {"score": 5, "decision": "approved"}

        assert session_client.post(submit_url(project, issue), body, format="json").status_code == 201
        assert state_name(issue) == "Ready to Publish"

    def test_second_review_of_the_same_draft_is_refused(self, session_client, workspace, project):
        issue = make_issue(project)
        other_admin = client_for(make_user(workspace, project, role=20))
        session_client.post(submit_url(project, issue), CHANGES, format="json")

        response = other_admin.post(submit_url(project, issue), APPROVE, format="json")

        assert response.status_code == 409
        assert response.data["code"] == "not_in_review"
        assert state_name(issue) == "Changes Requested"
        assert ContentReview.objects.count() == IssueComment.objects.count() == 1

    def test_nothing_is_saved_when_a_step_fails(self, session_client, project):
        issue = make_issue(project)

        with patch("plane.content_review.services._move_issue", side_effect=RuntimeError("boom")):
            response = session_client.post(submit_url(project, issue), APPROVE, format="json")

        assert response.status_code == 500
        assert state_name(issue) == "In Review"
        assert ContentReview.objects.count() == IssueComment.objects.count() == 0

    def test_work_item_must_belong_to_the_project(self, session_client, workspace, project, create_user):
        other = make_issue(make_project(workspace, create_user, "OT"))

        assert session_client.post(submit_url(project, other), APPROVE, format="json").status_code == 404
        assert state_name(other) == "In Review"

    def test_feedback_is_escaped(self, session_client, project):
        issue = make_issue(project)
        body = {**APPROVE, "feedback": "<script>alert(1)</script>\nSecond & last"}

        session_client.post(submit_url(project, issue), body, format="json")

        html = IssueComment.objects.get(issue=issue).comment_html
        assert "<script>" not in html
        assert "<p>&lt;script&gt;alert(1)&lt;/script&gt;</p><p>Second &amp; last</p>" in html

    def test_project_without_the_review_states(self, session_client, workspace, create_user):
        plain = make_project(workspace, create_user, "PL", {"Writing": "started", "In Review": "started"})
        issue = make_issue(plain)

        response = session_client.post(submit_url(plain, issue), APPROVE, format="json")

        assert (response.status_code, response.data["code"]) == (400, "review_not_set_up")
        assert session_client.get(reviews_url(plain, "queue/")).data["code"] == "review_not_set_up"

    @pytest.mark.parametrize("score,decision", [(0, "changes_requested"), (11, "approved"), (4, "approved"), (7, "x")])
    def test_database_refuses_bad_rows(self, project, score, decision):
        issue = make_issue(project)
        with pytest.raises(IntegrityError), transaction.atomic():
            ContentReview.objects.create(project=project, issue=issue, score=score, decision=decision)


@pytest.mark.contract
class TestReviewQueue:
    def queue(self, client, project):
        response = client.get(reviews_url(project, "queue/"))
        assert response.status_code == 200
        return {item["id"]: item for item in response.data}

    def test_only_items_in_review_are_listed(self, session_client, project):
        waiting = make_issue(project)
        for state in STATES:
            if state != "In Review":
                make_issue(project, state=state)

        assert list(self.queue(session_client, project)) == [waiting.id]

    def test_drafts_come_from_links_description_and_comments(self, session_client, project, create_user):
        pages = [make_page(project, create_user, name=f"Page {number}") for number in range(4)]
        issue = make_issue(
            project, description_html=f'<p><a href="{page_url(project, pages[1], host="http://old.example")}">x</a></p>'
        )
        link(issue, page_url(project, pages[0]), title="Blog")
        link(issue, "https://slides.example.com/deck", title="Slides")
        link(issue, "javascript:alert(1)", title="Bad")
        IssueComment.objects.create(
            issue=issue, project=project, comment_html=f"<p>Pasted: {page_url(project, pages[2])}</p>"
        )
        # The same page again adds nothing
        IssueComment.objects.create(
            issue=issue, project=project, comment_html=f'<p><a href="{page_url(project, pages[0])}">again</a></p>'
        )

        item = self.queue(session_client, project)[issue.id]

        assert [(draft["title"], draft["status"]) for draft in item["drafts"]] == [
            ("Blog", "available"),
            ("Page 1", "available"),
            ("Page 2", "available"),
        ]
        assert item["external_links"] == [{"url": "https://slides.example.com/deck", "title": "Slides"}]

    def test_outside_links_in_text_are_named_by_their_link_text(self, session_client, project):
        html = (
            '<p><a href="https://docs.example.com/1">Draft.docx</a> '
            '<a href="https://docs.example.com/2">https://docs.example.com/2</a> '
            '<a href="mailto:a@example.com">Mail</a></p>'
        )
        issue = make_issue(project, description_html=html)

        assert self.queue(session_client, project)[issue.id]["external_links"] == [
            {"url": "https://docs.example.com/1", "title": "Draft.docx"},
            {"url": "https://docs.example.com/2", "title": ""},
        ]

    def test_unreadable_drafts_are_flagged_without_their_name(self, session_client, workspace, project, create_user):
        writer = make_user(workspace, project)
        private = make_page(project, writer, access=Page.PRIVATE_ACCESS, name="Secret plan")
        archived = make_page(project, writer, name="Old secret", archived_at="2026-01-01")
        elsewhere = make_page(make_project(workspace, create_user, "EL"), writer, name="Other secret")
        issue = make_issue(project)
        link(issue, page_url(project, private))
        link(issue, page_url(project, archived))
        # This project's URL with a page that belongs to another project
        link(issue, page_url(project, elsewhere))

        response = session_client.get(reviews_url(project, "queue/"))

        assert [draft["status"] for draft in response.data[0]["drafts"]] == ["private", "unavailable", "unavailable"]
        assert b"secret" not in response.content.lower()

    def test_feedback_links_are_not_drafts(self, session_client, project, create_user):
        example = make_page(project, create_user, name="Example")
        issue = make_issue(project)
        body = {**CHANGES, "feedback": f"Like {page_url(project, example)}"}
        session_client.post(submit_url(project, issue), body, format="json")
        Issue.objects.filter(pk=issue.pk).update(state=State.objects.get(project=project, name="In Review"))

        item = self.queue(session_client, project)[issue.id]

        assert item["drafts"] == []
        assert [(review["score"], review["round"]) for review in item["past_reviews"]] == [(4, 1)]


@pytest.mark.contract
class TestReviewHistory:
    def test_history_and_averages(self, session_client, workspace, project, create_user):
        ana, ben = make_user(workspace, project), make_user(workspace, project)
        in_review = State.objects.get(project=project, name="In Review")
        first, second = make_issue(project, writers=[ana]), make_issue(project, writers=[ana, ben])
        session_client.post(submit_url(project, first), CHANGES, format="json")
        Issue.objects.filter(pk=first.pk).update(state=in_review)
        session_client.post(submit_url(project, first), APPROVE, format="json")
        session_client.post(submit_url(project, second), {**APPROVE, "score": 6}, format="json")

        history = session_client.get(reviews_url(project)).data
        summary = session_client.get(reviews_url(project, "summary/")).data

        assert [(row["score"], row["round"]) for row in history["results"]] == [(6, 1), (8, 2), (4, 1)]
        assert history["results"][1]["issue_id"] == str(first.id)
        assert (summary["reviews"], summary["approved"], summary["changes_requested"]) == (3, 2, 1)
        assert summary["average_score"] == pytest.approx(6)
        assert summary["reviews_to_approval"] == pytest.approx(1.5)
        writers = {row["user_id"]: row for row in summary["writers"]}
        assert (writers[ana.id]["reviews"], writers[ana.id]["average_score"]) == (3, pytest.approx(6))
        assert writers[ana.id]["reviews_to_approval"] == pytest.approx(1.5)
        assert (writers[ben.id]["reviews"], writers[ben.id]["average_score"]) == (1, pytest.approx(6))
        assert [(row["user_id"], row["reviews"]) for row in summary["reviewers"]] == [(create_user.id, 3)]

    def test_history_keeps_the_writers_of_that_time(self, session_client, workspace, project):
        ana, ben = make_user(workspace, project), make_user(workspace, project)
        issue = make_issue(project, writers=[ana])
        session_client.post(submit_url(project, issue), APPROVE, format="json")
        IssueAssignee.objects.filter(issue=issue).update(assignee=ben)

        assert ContentReview.objects.get().writers.get() == ana

    def test_other_projects_are_not_included(self, session_client, workspace, project, create_user):
        other = make_project(workspace, create_user, "OT")
        session_client.post(submit_url(other, make_issue(other)), APPROVE, format="json")

        assert session_client.get(reviews_url(project)).data["results"] == []
        assert session_client.get(reviews_url(project, "summary/")).data["reviews"] == 0


@pytest.mark.contract
class TestSendForReview:
    @pytest.mark.parametrize("state", ["Writing", "Changes Requested"])
    def test_writer_sends_a_linked_draft(self, workspace, project, state, django_capture_on_commit_callbacks):
        writer = make_user(workspace, project)
        issue = make_issue(project, state=state, writers=[writer])
        link(issue, page_url(project, make_page(project, writer)))

        with (
            patch("plane.content_review.services.issue_activity.delay") as activity,
            django_capture_on_commit_callbacks(execute=True),
        ):
            response = client_for(writer).post(send_url(project, issue))

        assert response.status_code == 200
        assert response.data["state_id"] == State.objects.get(project=project, name="In Review").id
        assert state_name(issue) == "In Review"
        assert activity.call_args.kwargs["type"] == "issue.activity.updated"

    def test_outside_link_counts_as_a_draft(self, workspace, project):
        issue = make_issue(project, state="Writing")
        link(issue, "https://slides.example.com/deck")

        assert client_for(make_user(workspace, project)).post(send_url(project, issue)).status_code == 200

    def test_draft_must_be_linked_and_readable(self, workspace, project):
        writer = make_user(workspace, project)
        issue = make_issue(project, state="Writing")

        response = client_for(writer).post(send_url(project, issue))
        assert (response.status_code, response.data["code"]) == (400, "no_draft")

        # The writer can open their own private page, but reviewers cannot
        link(issue, page_url(project, make_page(project, writer, access=Page.PRIVATE_ACCESS)))
        response = client_for(writer).post(send_url(project, issue))
        assert (response.status_code, response.data["code"]) == (400, "draft_private")
        assert state_name(issue) == "Writing"

    @pytest.mark.parametrize(
        "state,code",
        [
            ("In Review", "already_in_review"),
            ("Ready to Publish", "already_finished"),
            ("Published", "already_finished"),
            ("Cancelled", "already_finished"),
        ],
    )
    def test_finished_items_are_not_sent_back(self, session_client, project, create_user, state, code):
        issue = make_issue(project, state=state)
        link(issue, page_url(project, make_page(project, create_user)))

        response = session_client.post(send_url(project, issue))

        assert (response.status_code, response.data["code"]) == (409, code)
        assert state_name(issue) == state

    def test_guests_are_refused(self, workspace, project):
        issue = make_issue(project, state="Writing")
        link(issue, "https://slides.example.com/deck")

        response = client_for(make_user(workspace, project, role=5)).post(send_url(project, issue))

        assert response.status_code == 403
        assert state_name(issue) == "Writing"


@pytest.mark.contract
class TestReviewSettings:
    def save(self, client, project, *names):
        return client.put(reviews_url(project, "settings/"), state_ids(project, *names), format="json")

    def test_states_are_matched_by_name_until_an_admin_chooses(self, session_client, workspace, project, create_user):
        defaults = state_ids(project, "In Review", "Ready to Publish", "Changes Requested")
        assert read_settings(session_client, project) == {**defaults, "is_saved": False}

        plain = make_project(workspace, create_user, "PL", {"Writing": "started", "In Review": "started"})
        in_review = str(State.objects.get(project=plain, name="In Review").id)
        assert read_settings(session_client, plain) == {
            "in_review": in_review,
            "ready_to_publish": None,
            "changes_requested": None,
            "is_saved": False,
        }

    def test_reviews_follow_the_chosen_states(self, session_client, workspace, project):
        writer = make_user(workspace, project)
        issue = make_issue(project, state="Writing", writers=[writer])
        link(issue, "https://docs.example.com/draft")
        waiting_before = make_issue(project, state="In Review")

        response = self.save(session_client, project, "Changes Requested", "Published", "Writing")
        assert response.status_code == 200
        assert read_settings(session_client, project)["is_saved"] is True

        assert client_for(writer).post(send_url(project, issue)).status_code == 200
        assert state_name(issue) == "Changes Requested"
        assert [str(item["id"]) for item in session_client.get(reviews_url(project, "queue/")).data] == [str(issue.id)]
        assert session_client.post(submit_url(project, waiting_before), APPROVE, format="json").status_code == 409

        response = session_client.post(submit_url(project, issue), CHANGES, format="json")
        assert state_name(issue) == response.data["state_name"] == "Writing"

        assert client_for(writer).post(send_url(project, issue)).status_code == 200
        response = session_client.post(submit_url(project, issue), APPROVE, format="json")
        assert state_name(issue) == response.data["state_name"] == "Published"
        assert (response.data["round"], ContentReview.objects.count()) == (2, 2)
        # Plane relies on this date for finished work
        assert Issue.objects.get(pk=issue.pk).completed_at is not None

    def test_any_project_can_use_reviews(self, session_client, workspace, create_user):
        states = {"Doing": "started", "Checking": "started", "Done": "completed"}
        plain = make_project(workspace, create_user, "PL", states)
        issue = make_issue(plain, state="Checking")

        assert self.save(session_client, plain, "Checking", "Done", "Doing").status_code == 200
        assert session_client.post(submit_url(plain, issue), APPROVE, format="json").status_code == 201
        assert state_name(issue) == "Done"

    def test_renaming_a_chosen_state_changes_nothing(self, session_client, project):
        self.save(session_client, project, "In Review", "Ready to Publish", "Changes Requested")
        before = read_settings(session_client, project)

        State.objects.filter(project=project, name="In Review").update(name="Waiting")

        assert read_settings(session_client, project) == before

    def test_deleting_a_chosen_state_pauses_reviews(self, session_client, project):
        """Work must not move to a state nobody chose, not even to the one with the default name."""
        self.save(session_client, project, "In Review", "Ready to Publish", "Writing")
        issue = make_issue(project)
        State.objects.get(project=project, name="Writing").delete()

        settings = read_settings(session_client, project)
        assert (settings["changes_requested"], settings["is_saved"]) == (None, True)
        response = session_client.post(submit_url(project, issue), CHANGES, format="json")
        assert (response.status_code, response.data["code"]) == (400, "review_not_set_up")
        assert state_name(issue) == "In Review"

        response = self.save(session_client, project, "In Review", "Ready to Publish", "Changes Requested")
        assert response.status_code == 200
        assert session_client.post(submit_url(project, issue), CHANGES, format="json").status_code == 201

    def test_saving_again_replaces_the_choice(self, session_client, workspace, project, create_user):
        self.save(session_client, project, "In Review", "Ready to Publish", "Writing")
        other_admin = make_user(workspace, project, role=20)
        self.save(client_for(other_admin), project, "In Review", "Published", "Changes Requested")

        saved = ContentReviewSettings.objects.get(project=project)
        assert saved.ready_to_publish_state.name == "Published"
        assert saved.changes_requested_state.name == "Changes Requested"
        assert (saved.updated_by, saved.workspace) == (other_admin, workspace)

    @pytest.mark.parametrize(
        "names,code",
        [
            (("In Review", "In Review", "Writing"), "same_state"),
            (("In Review", "Writing", "Writing"), "same_state"),
            (("Published", "Ready to Publish", "Writing"), "invalid_state"),
            (("In Review", "Cancelled", "Writing"), "invalid_state"),
            (("In Review", "Ready to Publish", "Cancelled"), "invalid_state"),
        ],
    )
    def test_unusable_choices_are_refused(self, session_client, project, names, code):
        response = self.save(session_client, project, *names)

        assert (response.status_code, response.data["code"]) == (400, code)
        assert ContentReviewSettings.objects.count() == 0

    def test_states_must_belong_to_the_project(self, session_client, workspace, project, create_user):
        other = make_project(workspace, create_user, "OT")
        body = state_ids(project, "In Review", "Ready to Publish", "Writing")
        foreign = state_ids(other, "In Review", "Ready to Publish", "Writing")

        response = session_client.put(
            reviews_url(project, "settings/"),
            {**body, "changes_requested": foreign["changes_requested"]},
            format="json",
        )
        assert (response.status_code, response.data["code"]) == (400, "invalid_state")

        for bad in ({}, {**body, "in_review": None}, {**body, "in_review": "nope"}):
            assert session_client.put(reviews_url(project, "settings/"), bad, format="json").status_code == 400
        assert ContentReviewSettings.objects.count() == 0

    @pytest.mark.parametrize("role", [15, 5])
    def test_only_admins_change_the_settings(self, workspace, project, role):
        client = client_for(make_user(workspace, project, role=role))

        assert read_settings(client, project)["is_saved"] is False
        assert self.save(client, project, "In Review", "Published", "Writing").status_code == 403
        assert client_for(make_user(workspace)).get(reviews_url(project, "settings/")).status_code == 403
        assert ContentReviewSettings.objects.count() == 0

    def test_work_can_return_even_when_its_state_was_regrouped(self, workspace, project):
        """Dragging a state to another group must not trap the work that needs changes."""
        writer = make_user(workspace, project)
        issue = make_issue(project, state="Changes Requested", writers=[writer])
        link(issue, "https://docs.example.com/draft")
        State.objects.filter(project=project, name="Changes Requested").update(group="cancelled")

        assert client_for(writer).post(send_url(project, issue)).status_code == 200
        assert state_name(issue) == "In Review"
