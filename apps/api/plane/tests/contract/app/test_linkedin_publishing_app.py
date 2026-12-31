# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# The stand-ins are fixtures, so tests import them and then have arguments with the same names
# ruff: noqa: F401, F811

"""Connecting LinkedIn, and publishing an approved post there. LinkedIn is a stand-in: nothing is ever posted."""

from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from plane.content_review import publishing
from plane.content_review.linkedin_client import from_commentary, to_commentary
from plane.content_review.models import (
    ContentPost,
    LinkedInConnection,
    LinkedInPage,
    LinkedInPost,
    LinkedInPublication,
)
from plane.db.models import FileAsset, IssueComment

from .content_fakes import answer, jpeg, linkedin, mp4, no_network, png, storage
from .test_content_post_editor_app import add_file, draft_url, pdf, save
from .test_content_review_app import (
    client_for,
    make_issue,
    make_project,
    make_user,
    reviews_url,
    send_url,
    state_name,
    submit_url,
)

CALLBACK = "/api/content-reviews/linkedin/callback/"


@pytest.fixture(autouse=True)
def _no_background_tasks(mock_celery):
    yield mock_celery


@pytest.fixture
def project(db, workspace, create_user):
    return make_project(workspace, create_user, "PU")


@pytest.fixture
def writer(workspace, project):
    return make_user(workspace, project)


@pytest.fixture
def admin(create_user):
    client = APIClient()
    client.force_login(create_user)
    return client


def add_account(admin, project, client_id="app", client_secret="s3cret"):
    """Save the keys of the LinkedIn app. Returns the address of the new account."""
    keys = {"client_id": client_id, "client_secret": client_secret}
    response = admin.post(reviews_url(project, "linkedin/"), keys, format="json")
    assert response.status_code == 200, response.data
    return account_url(project, response.data["linkedin"]["accounts"][-1])


def account_url(project, account):
    return reviews_url(project, f"linkedin/{account['id']}/")


def accounts_of(admin, project):
    return admin.get(reviews_url(project, "connections/")).data["linkedin"]["accounts"]


def sign_in(admin, url, **query):
    """What a page admin does: go to LinkedIn, allow it, and come back."""
    state = parse_qs(urlsplit(admin.post(f"{url}sign-in/").data["url"]).query)["state"][0]
    return admin.get(CALLBACK, {"state": state, **(query or {"code": "code-1"})})


def connect(admin, project, **query):
    return sign_in(admin, add_account(admin, project), **query)


def choose_pages(admin, project, *names):
    """Tick these pages in every account that has them."""
    for account in accounts_of(admin, project):
        body = {"active_page_ids": [str(row["id"]) for row in account["pages"] if row["name"] in names]}
        assert admin.put(account_url(project, account), body, format="json").status_code == 200


@pytest.fixture
def page(admin, project, linkedin):
    connect(admin, project)
    choose_pages(admin, project, "CloudPro AI")
    linkedin.calls.clear()
    return LinkedInPage.objects.get(name="CloudPro AI")


def approve(admin, issue, writer, **values):
    client = client_for(writer)
    version = save(client, issue, **{"text": "We measured it. #cloud", **values}).data["version"]
    assert client.post(send_url(issue.project, issue)).status_code == 200
    body = {"score": 8, "decision": "approved", "post_version": version}
    assert admin.post(submit_url(issue.project, issue), body, format="json").status_code == 201
    return version


@pytest.fixture
def issue(project, writer):
    return make_issue(project, state="Writing", writers=[writer])


def start(client, issue, page, version):
    return client.post(draft_url(issue, "publication/"), {"page_id": str(page.id), "version": version}, format="json")


def run(issue):
    publishing.publish(LinkedInPublication.objects.filter(issue=issue).first().id)


def current(client, issue):
    return client.get(draft_url(issue)).data


@pytest.mark.contract
class TestConnect:
    def test_a_page_admin_connects_the_pages(self, admin, create_user, project, linkedin):
        response = connect(admin, project)

        assert response.status_code == 302
        assert response.url.endswith(f"/projects/{project.id}/review?tab=settings&linkedin=connected")
        connection = LinkedInConnection.objects.get()
        assert connection.connected_by == create_user
        # Nothing that opens LinkedIn is readable in the database
        for value in (connection.client_secret, connection.access_token):
            assert value and "s3cret" not in value and "access-1" not in value
        [data] = accounts_of(admin, project)
        assert (data["is_connected"], data["expires_soon"]) == (True, False)
        assert [(row["name"], row["is_active"]) for row in data["pages"]] == [("CloudPro AI", False), ("D2I", False)]
        assert "s3cret" not in str(data) and "access-1" not in str(data)

    def test_the_sign_in_asks_for_the_right_things(self, admin, project, linkedin):
        body = {"client_id": "app"}
        assert admin.post(reviews_url(project, "linkedin/"), body, format="json").data["code"] == "secret_needed"
        url = add_account(admin, project)
        query = parse_qs(urlsplit(admin.post(f"{url}sign-in/").data["url"]).query)
        assert query["redirect_uri"][0].endswith(CALLBACK)
        assert query["client_id"] == ["app"]
        assert "w_organization_social" in query["scope"][0]

    def test_only_the_browser_that_started_can_finish(self, admin, workspace, project, linkedin):
        url = add_account(admin, project)
        state = parse_qs(urlsplit(admin.post(f"{url}sign-in/").data["url"]).query)["state"][0]
        other = APIClient()
        other.force_login(make_user(workspace, project, role=20))
        assert other.get(CALLBACK, {"state": state, "code": "x"}).status_code == 400
        assert admin.get(CALLBACK, {"state": f"{state}x", "code": "x"}).status_code == 400
        assert admin.get(CALLBACK, {"state": state, "code": "x"}).status_code == 302
        # Each sign-in works once
        assert admin.get(CALLBACK, {"state": state, "code": "x"}).status_code == 400

    def test_a_refused_sign_in_connects_nothing(self, admin, project, linkedin):
        assert "linkedin=cancelled" in connect(admin, project, error="user_cancelled_login").url
        linkedin.scope = "r_organization_social"
        assert "linkedin=no_permission" in connect(admin, project).url
        linkedin.fail("accessToken", answer(400, {"error_description": "bad code"}))
        assert "linkedin=refused" in connect(admin, project).url
        assert not LinkedInConnection.objects.get().access_token

    def test_only_admins_reach_the_connections(self, admin, workspace, project, writer):
        url = add_account(admin, project)
        for user in (writer, make_user(workspace, project, role=5)):
            client = client_for(user)
            assert client.get(reviews_url(project, "connections/")).status_code == 403
            assert client.post(reviews_url(project, "linkedin/"), {}, format="json").status_code == 403
            assert client.put(url, {}, format="json").status_code == 403
            assert client.post(f"{url}sign-in/").status_code == 403
            assert client.delete(url).status_code == 403

    def test_disconnecting_forgets_the_secrets_and_keeps_the_pages(self, admin, project, page):
        [account] = accounts_of(admin, project)
        [data] = admin.delete(account_url(project, account)).data["linkedin"]["accounts"]
        assert data["is_connected"] is False
        connection = LinkedInConnection.objects.get()
        assert (connection.client_secret, connection.access_token, connection.refresh_token) == ("", "", "")
        assert LinkedInPage.objects.count() == 2

    def test_admins_are_warned_before_the_connection_expires(self, admin, project, page):
        LinkedInConnection.objects.update(access_expires_at=timezone.now() + timedelta(days=13))
        [data] = accounts_of(admin, project)
        assert (data["is_connected"], data["expires_soon"]) == (True, True)
        LinkedInConnection.objects.update(access_expires_at=timezone.now() - timedelta(minutes=1))
        assert accounts_of(admin, project)[0]["is_connected"] is False


@pytest.mark.unit
class TestText:
    @pytest.mark.parametrize(
        "text,commentary",
        [
            ("Plain text, 50% & more!", "Plain text, 50% & more!"),
            ("#Cloud and #KI", "#Cloud and #KI"),
            ("#cloud_pro", r"{hashtag|\#|cloud\_pro}"),
            ("C# (new) [a] {b} <c> a|b *x* _y_ ~z~ @me", None),
            ("a\\b", r"a\\b"),
            ("Number # 1, a#b", r"Number \# 1, a\#b"),
            ("Zeile 1\n\n👋 #zwei", None),
        ],
    )
    def test_text_arrives_as_it_was_written(self, text, commentary):
        if commentary:
            assert to_commentary(text) == commentary
        assert from_commentary(to_commentary(text)) == text

    def test_what_linkedin_sends_back_is_readable(self):
        assert from_commentary(r"Hi @[Ann \(A\)](urn:li:person:1) {hashtag|\#|cloud\_pro}") == "Hi Ann (A) #cloud_pro"


@pytest.mark.contract
class TestPublish:
    def test_an_approved_post_is_published_and_connected(self, admin, create_user, writer, issue, page, linkedin):
        version = approve(admin, issue, writer)
        before = current(admin, issue)
        assert (before["publish_problem"], [row["name"] for row in before["pages"]]) == (None, ["CloudPro AI"])

        assert start(admin, issue, page, version).data["publication"]["status"] == "queued"
        # Nothing is public yet, and nobody can change the post now
        assert not linkedin.made("POST", "/rest/posts")
        assert save(client_for(writer), issue, text="x").data["code"] == "post_publishing"
        run(issue)

        [call] = linkedin.made("POST", "/rest/posts")
        assert call["json"]["author"] == "urn:li:organization:111"
        assert call["json"]["commentary"] == "We measured it. #cloud"
        assert (call["json"]["visibility"], call["json"]["lifecycleState"]) == ("PUBLIC", "PUBLISHED")
        assert "content" not in call["json"]
        assert state_name(issue) == "Published"
        post = ContentPost.objects.get()
        assert (post.writer, post.points, post.page_post.page) == (writer, 15, page)
        assert post.link == f"https://www.linkedin.com/feed/update/{post.page_post.urn}/"
        comment = IssueComment.objects.get(comment_html__contains=post.page_post.urn)
        assert comment.actor == create_user
        after = current(admin, issue)
        assert (after["publication"]["status"], after["publication"]["is_finished"]) == ("published", True)
        assert after["lock"] == "published"

    def test_images_are_sent_with_their_descriptions(self, admin, writer, issue, page, linkedin, storage):
        client = client_for(writer)
        first = add_file(client, issue, storage, png())
        second = add_file(client, issue, storage, jpeg(), file_type="image/jpeg")
        files = [{"asset_id": first, "alt_text": "One"}, {"asset_id": second, "alt_text": ""}]
        start(admin, issue, page, approve(admin, issue, writer, attachment="images", files=files))
        run(issue)

        [call] = linkedin.made("POST", "/rest/posts")
        images = call["json"]["content"]["multiImage"]["images"]
        assert [image.get("altText") for image in images] == ["One", None]
        assert sorted(linkedin.uploads.values()) == sorted([png(), jpeg()])

    def test_one_image_is_a_media_post(self, admin, writer, issue, page, linkedin, storage):
        files = [{"asset_id": add_file(client_for(writer), issue, storage, png()), "alt_text": "One"}]
        start(admin, issue, page, approve(admin, issue, writer, attachment="images", files=files))
        run(issue)
        media = linkedin.made("POST", "/rest/posts")[0]["json"]["content"]["media"]
        assert media["id"].startswith("urn:li:image:") and media["altText"] == "One"

    def test_a_video_is_sent_in_parts(self, admin, writer, issue, page, linkedin, storage):
        content = mp4(size=9 * 1024 * 1024)
        video = add_file(client_for(writer), issue, storage, content, file_type="video/mp4", kind="video", name="a.mp4")
        start(admin, issue, page, approve(admin, issue, writer, attachment="video", files=[{"asset_id": video}]))
        run(issue)

        assert b"".join(linkedin.uploads.values()) == content
        assert len(linkedin.uploads) == 3
        # These addresses are signed, and LinkedIn refuses them together with a token
        assert all("Authorization" not in call["headers"] for call in linkedin.made("PUT", "/upload/"))
        final = linkedin.made("POST", "finalizeUpload")[0]["json"]["finalizeUploadRequest"]
        assert (final["uploadToken"], final["uploadedPartIds"]) == ("token", list(linkedin.uploads))
        assert linkedin.made("POST", "/rest/posts")[0]["json"]["content"]["media"]["id"].startswith("urn:li:video:")

    def test_a_document_has_a_title(self, admin, writer, issue, page, linkedin, storage):
        document = add_file(
            client_for(writer), issue, storage, pdf(3), file_type="application/pdf", kind="document", name="Report.pdf"
        )
        files = [{"asset_id": document}]
        start(admin, issue, page, approve(admin, issue, writer, attachment="document", files=files))
        run(issue)
        assert linkedin.made("POST", "/rest/posts")[0]["json"]["content"]["media"]["title"] == "Report.pdf"

    def test_a_link_is_sent_as_a_card(self, admin, writer, issue, page, linkedin, storage):
        picture = add_file(client_for(writer), issue, storage, png(), kind="link")
        values = {"link_url": "https://example.com", "link_title": "T", "link_description": "D"}
        version = approve(admin, issue, writer, attachment="link", files=[{"asset_id": picture}], **values)
        start(admin, issue, page, version)
        run(issue)
        article = linkedin.made("POST", "/rest/posts")[0]["json"]["content"]["article"]
        assert (article["source"], article["title"], article["description"]) == ("https://example.com", "T", "D")
        assert article["thumbnail"].startswith("urn:li:image:")

    def test_only_reviewers_and_admins_publish(self, admin, workspace, project, writer, issue, page):
        version = approve(admin, issue, writer)
        for user in (writer, make_user(workspace, project, role=5)):
            assert start(client_for(user), issue, page, version).status_code == 403
        assert current(client_for(writer), issue)["can_publish"] is False
        assert not LinkedInPublication.objects.exists()

    def test_only_an_approved_post_can_be_published(self, admin, writer, issue, page):
        client = client_for(writer)
        version = save(client, issue, text="Not reviewed").data["version"]
        assert start(admin, issue, page, version).data["code"] == "not_approved"
        version = approve(admin, issue, writer)
        changed = save(client, issue, text="Changed").data["version"]
        for asked in (version, changed):
            assert start(admin, issue, page, asked).data["code"] == "changed_after_approval"

    def test_a_post_needs_one_writer(self, admin, workspace, project, writer, issue, page):
        version = approve(admin, issue, writer)
        issue.issue_assignee.all().delete()
        assert start(admin, issue, page, version).data["code"] == "needs_one_writer"

    def test_pages_that_the_project_does_not_use_are_refused(self, admin, writer, issue, page):
        other = LinkedInPage.objects.get(name="D2I")
        assert start(admin, issue, other, approve(admin, issue, writer)).data["code"] == "invalid_page"

    def test_the_daily_limit_is_checked_before_anything_starts(self, admin, writer, issue, page):
        version = approve(admin, issue, writer)
        LinkedInConnection.objects.update(calls_on=timezone.now().date(), calls_made=95)
        assert start(admin, issue, page, version).data["code"] == "daily_limit"
        LinkedInConnection.objects.update(calls_on=timezone.now().date() - timedelta(days=1))
        assert start(admin, issue, page, version).status_code == 200


@pytest.mark.contract
class TestNeverTwice:
    def test_a_second_click_does_nothing(self, admin, writer, issue, page, linkedin):
        version = approve(admin, issue, writer)
        assert start(admin, issue, page, version).status_code == 200
        assert start(admin, issue, page, version).data["code"] == "already_publishing"
        run(issue)
        run(issue)
        assert start(admin, issue, page, version).status_code == 409
        assert len(linkedin.made("POST", "/rest/posts")) == 1

    def test_the_database_allows_one_publication(self, project, issue, page):
        values = {"project": project, "issue": issue, "page": page, "post_version": "x"}
        LinkedInPublication.objects.create(status="failed", **values)
        LinkedInPublication.objects.create(status="unsure", **values)
        with pytest.raises(IntegrityError), transaction.atomic():
            LinkedInPublication.objects.create(status="queued", **values)

    def test_what_linkedin_refuses_can_be_tried_again(self, admin, writer, issue, page, linkedin):
        version = approve(admin, issue, writer)
        linkedin.fail("POST https://api.linkedin.com/rest/posts", answer(422, {"message": "Too long"}))
        start(admin, issue, page, version)
        run(issue)

        publication = current(admin, issue)["publication"]
        assert (publication["status"], publication["error_message"]) == ("failed", "Too long")
        assert state_name(issue) == "Ready to Publish"
        assert current(admin, issue)["lock"] is None

        start(admin, issue, page, version)
        run(issue)
        assert state_name(issue) == "Published"

    @pytest.mark.parametrize("result", [requests.ReadTimeout(), answer(502), answer(201)])
    def test_without_a_clear_answer_a_person_decides(self, admin, writer, issue, page, linkedin, result):
        version = approve(admin, issue, writer)
        linkedin.fail("POST https://api.linkedin.com/rest/posts", result)
        start(admin, issue, page, version)
        run(issue)

        assert current(admin, issue)["publication"]["status"] == "unsure"
        assert state_name(issue) == "Ready to Publish"
        assert start(admin, issue, page, version).data["code"] == "already_publishing"

        answer_url = draft_url(issue, "publication/")
        assert client_for(writer).patch(answer_url, {"is_on_page": False}, format="json").status_code == 403
        assert admin.patch(answer_url, {"is_on_page": False}, format="json").status_code == 200
        assert start(admin, issue, page, version).status_code == 200

    def test_a_post_that_turns_out_to_be_there(self, admin, writer, issue, page, linkedin):
        linkedin.fail("POST https://api.linkedin.com/rest/posts", requests.ReadTimeout())
        version = approve(admin, issue, writer)
        start(admin, issue, page, version)
        run(issue)
        admin.patch(draft_url(issue, "publication/"), {"is_on_page": True}, format="json")
        assert state_name(issue) == "Published"
        assert start(admin, issue, page, version).status_code == 409

    @pytest.mark.parametrize(
        "status,age,expected",
        [
            ("queued", 31, "failed"),
            ("uploading", 61, "failed"),
            ("posting", 11, "unsure"),
            ("queued", 5, "queued"),
            ("uploading", 30, "uploading"),
            ("posting", 5, "posting"),
        ],
    )
    def test_a_server_that_stopped_halfway(self, admin, writer, issue, page, status, age, expected):
        start(admin, issue, page, approve(admin, issue, writer))
        LinkedInPublication.objects.update(status=status, updated_at=timezone.now() - timedelta(minutes=age))
        assert current(admin, issue)["publication"]["status"] == expected

    def test_an_attempt_that_was_given_up_does_not_wake_up(self, admin, writer, issue, page, linkedin):
        start(admin, issue, page, approve(admin, issue, writer))
        LinkedInPublication.objects.update(status="failed")
        run(issue)
        assert not linkedin.calls

    def test_a_crash_after_posting_is_finished_later(self, admin, project, writer, issue, page, linkedin):
        start(admin, issue, page, approve(admin, issue, writer))
        with patch("plane.content_review.publishing.create_post", side_effect=RuntimeError("boom")):
            run(issue)
        assert current(admin, issue)["publication"]["status"] == "published"
        assert state_name(issue) == "Ready to Publish"

        for _ in range(2):
            publishing.finish_all(project.id)

        assert state_name(issue) == "Published"
        assert len(linkedin.made("POST", "/rest/posts")) == 1
        assert (ContentPost.objects.count(), LinkedInPost.objects.count()) == (1, 1)
        assert IssueComment.objects.filter(comment_html__contains="Published on LinkedIn").count() == 1

    def test_a_file_that_was_replaced_after_the_approval_is_not_published(
        self,
        admin,
        writer,
        issue,
        page,
        linkedin,
        storage,
    ):
        files = [{"asset_id": add_file(client_for(writer), issue, storage, png())}]
        start(admin, issue, page, approve(admin, issue, writer, attachment="images", files=files))
        # The address for the upload works for a while longer
        storage.put(FileAsset.objects.get().asset.name, png(300, 300))
        run(issue)
        assert current(admin, issue)["publication"]["error_code"] == "file_changed"
        assert not linkedin.made("POST", "/rest/posts")

    def test_work_that_goes_back_while_files_upload_is_not_published(
        self,
        admin,
        project,
        writer,
        issue,
        page,
        linkedin,
    ):
        start(admin, issue, page, approve(admin, issue, writer))
        issue.state = project.project_state.get(name="In Review")
        issue.save()
        run(issue)
        assert current(admin, issue)["publication"]["error_code"] == "not_ready"
        assert not linkedin.made("POST", "/rest/posts")
