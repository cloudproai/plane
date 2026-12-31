# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A project whose LinkedIn pages belong to different LinkedIn accounts: CloudPro AI to one, D2I to another."""

# ruff: noqa: F401, F811

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from plane.content_review import linkedin_sync, tasks
from plane.content_review.linkedin import calls_left
from plane.content_review.models import ContentPost, LinkedInConnection, LinkedInPage, LinkedInPost, LinkedInPublication
from plane.db.models import IssueComment

from .content_fakes import answer, linkedin, no_network
from .test_content_review_app import make_project, make_user, reviews_url
from .test_linkedin_numbers_app import OTHER, TEXT, published
from .test_linkedin_publishing_app import (
    account_url,
    accounts_of,
    add_account,
    admin,
    approve,
    choose_pages,
    connect,
    current,
    issue,
    run,
    sign_in,
    start,
)


@pytest.fixture(autouse=True)
def _no_background_tasks(mock_celery):
    yield mock_celery


@pytest.fixture
def project(db, workspace, create_user):
    return make_project(workspace, create_user, "AC")


@pytest.fixture
def writer(workspace, project):
    return make_user(workspace, project)


@pytest.fixture
def both(admin, project, linkedin):
    """Both accounts are connected, each with its own page. Returns the pages."""
    linkedin.sign_in_as("cloudpro", "111")
    assert "linkedin=connected" in connect(admin, project).url
    linkedin.sign_in_as("d2i", "222")
    assert "linkedin=connected" in connect(admin, project).url
    choose_pages(admin, project, "CloudPro AI", "D2I")
    linkedin.calls.clear()
    return LinkedInPage.objects.get(organization_id="111"), LinkedInPage.objects.get(organization_id="222")


def pages_of(admin, project):
    return [[page["name"] for page in account["pages"]] for account in accounts_of(admin, project)]


@pytest.mark.contract
class TestTwoAccounts:
    def test_each_account_keeps_its_own_page(self, admin, project, both):
        accounts = accounts_of(admin, project)
        assert [account["is_connected"] for account in accounts] == [True, True]
        assert pages_of(admin, project) == [["CloudPro AI"], ["D2I"]]
        assert both[0].connection_id != both[1].connection_id

    def test_the_secret_of_the_app_is_entered_once(self, admin, project, both):
        first, second = LinkedInConnection.objects.all()
        admin.post(reviews_url(project, "linkedin/"), {"client_id": "app"}, format="json")
        third = LinkedInConnection.objects.exclude(pk__in=[first.pk, second.pk]).get()
        assert third.client_secret and not third.access_token
        # Another app has its own secret
        body = {"client_id": "app-2"}
        url = account_url(project, {"id": third.pk})
        assert admin.put(url, body, format="json").data["code"] == "secret_needed"
        assert admin.put(url, {**body, "client_secret": "other"}, format="json").status_code == 200
        first.refresh_from_db()
        third.refresh_from_db()
        assert third.client_secret != first.client_secret and first.client_id == "app"

    def test_an_account_that_was_not_finished_is_used_again(self, admin, project, both):
        add_account(admin, project)
        url = add_account(admin, project)
        assert len(accounts_of(admin, project)) == 3
        # And it can be taken away, without a trace
        assert len(admin.delete(url).data["linkedin"]["accounts"]) == 2

    def test_posts_and_numbers_come_from_both(self, admin, project, both, linkedin):
        LinkedInPage.objects.update(tracked_since=timezone.now() - timedelta(days=2))
        linkedin.add_post(TEXT, timezone.now() - timedelta(hours=25), page_id="111", impressions=500)
        linkedin.add_post(OTHER, timezone.now() - timedelta(hours=25), page_id="222", impressions=1200)
        linkedin_sync.sync(project.id)
        found = LinkedInPost.objects.values_list("page__name", "day1_counts__impressions").order_by("page__name")
        assert list(found) == [("CloudPro AI", 500), ("D2I", 1200)]
        assert [account["last_error"] for account in accounts_of(admin, project)] == ["", ""]

    def test_the_comment_comes_from_the_person_who_connected_that_page(
        self, admin, workspace, project, writer, both, linkedin
    ):
        owner = make_user(workspace, project, role=20)
        LinkedInConnection.objects.filter(pk=both[1].connection_id).update(connected_by=owner)
        work = published(project, writer)
        linkedin.add_post(TEXT, timezone.now(), page_id="222")
        linkedin_sync.sync(project.id)
        assert IssueComment.objects.get(issue=work).actor == owner

    def test_the_same_text_on_both_pages_is_left_to_a_person(self, project, writer, both, linkedin):
        published(project, writer)
        for page_id in ("111", "222"):
            linkedin.add_post(TEXT, timezone.now(), page_id=page_id)
        linkedin_sync.sync(project.id)
        assert LinkedInPost.objects.count() == 2
        assert not ContentPost.objects.exists()

    def test_a_piece_is_published_with_the_account_of_its_page(self, admin, writer, issue, both, linkedin):
        version = approve(admin, issue, writer)
        assert [page["name"] for page in current(admin, issue)["pages"]] == ["CloudPro AI", "D2I"]
        assert start(admin, issue, both[1], version).status_code == 200
        run(issue)
        assert LinkedInPublication.objects.get().status == "published"
        [call] = linkedin.made("POST", "/rest/posts")
        assert call["headers"]["Authorization"] == "Bearer d2i"

    def test_every_account_has_its_own_daily_limit(self, admin, writer, issue, both):
        LinkedInConnection.objects.filter(pk=both[0].connection_id).update(
            calls_on=timezone.now().date(), calls_made=95
        )
        version = approve(admin, issue, writer)
        assert start(admin, issue, both[0], version).data["code"] == "daily_limit"
        assert start(admin, issue, both[1], version).status_code == 200
        # Its own sign-in took two calls
        assert calls_left(both[1].connection) == 93

    def test_the_hourly_job_looks_at_each_project_once(self, project, both):
        with patch("plane.content_review.linkedin_sync.sync") as sync:
            tasks.sync_all_linkedin()
        sync.assert_called_once_with(project.id)


@pytest.mark.contract
class TestOneAccountStops:
    def test_the_other_page_goes_on(self, admin, project, writer, issue, both, linkedin):
        LinkedInConnection.objects.filter(pk=both[1].connection_id).update(
            access_expires_at=timezone.now() - timedelta(minutes=1)
        )
        linkedin.add_post(TEXT, timezone.now(), page_id="111")
        linkedin_sync.sync(project.id)
        assert LinkedInPost.objects.get().page == both[0]
        first, second = accounts_of(admin, project)
        assert (first["is_connected"], first["last_error"]) == (True, "")
        assert second["is_connected"] is False and "expired" in second["last_error"]
        # Nothing can be published on the page that Plane cannot reach
        version = approve(admin, issue, writer)
        assert [page["name"] for page in current(admin, issue)["pages"]] == ["CloudPro AI"]
        assert start(admin, issue, both[1], version).data["code"] == "invalid_page"

    def test_an_unexpected_problem_stops_only_its_account(self, project, both, linkedin):
        linkedin.fail("author=urn%3Ali%3Aorganization%3A111", ValueError("Unexpected"))
        linkedin.add_post(OTHER, timezone.now(), page_id="222")
        linkedin_sync.sync(project.id)
        assert LinkedInPost.objects.get().page == both[1]

    def test_disconnecting_one_keeps_the_other(self, admin, project, both):
        url = account_url(project, {"id": both[1].connection_id})
        first, second = admin.delete(url).data["linkedin"]["accounts"]
        assert (first["is_connected"], second["is_connected"]) == (True, False)
        # Its page was used, so the page, its posts and their points stay
        assert [page["name"] for page in second["pages"]] == ["D2I"]
        # The app is still known from the other account
        assert admin.put(url, {"client_id": "app"}, format="json").status_code == 200
        assert "linkedin=connected" in sign_in(admin, url).url
        assert LinkedInConnection.objects.count() == 2


@pytest.mark.contract
class TestWrongAccount:
    """The browser is often still signed in to LinkedIn with the other account."""

    def test_adding_the_same_account_again_changes_nothing(self, admin, project, linkedin):
        linkedin.sign_in_as("cloudpro", "111")
        connect(admin, project)
        assert "linkedin=same_account" in connect(admin, project).url
        first, second = accounts_of(admin, project)
        assert (first["is_connected"], second["is_connected"]) == (True, False)
        assert pages_of(admin, project) == [["CloudPro AI"], []]
        linkedin.sign_in_as("d2i", "222")
        assert "linkedin=connected" in sign_in(admin, account_url(project, second)).url
        assert pages_of(admin, project) == [["CloudPro AI"], ["D2I"]]

    def test_connecting_again_needs_the_account_of_the_page(self, admin, project, both, linkedin):
        before = LinkedInConnection.objects.get(pk=both[1].connection_id).access_token
        linkedin.sign_in_as("cloudpro", "111")
        url = account_url(project, {"id": both[1].connection_id})
        assert "linkedin=other_account" in sign_in(admin, url).url
        assert LinkedInConnection.objects.get(pk=both[1].connection_id).access_token == before
        assert pages_of(admin, project) == [["CloudPro AI"], ["D2I"]]

    def test_a_page_that_both_manage_stays_where_it_is(self, admin, project, linkedin):
        linkedin.sign_in_as("cloudpro", "111", "222")
        connect(admin, project)
        linkedin.pages["333"] = "Third page"
        linkedin.sign_in_as("d2i", "222", "333")
        connect(admin, project)
        assert pages_of(admin, project) == [["CloudPro AI", "D2I"], ["Third page"]]

    def test_an_account_takes_over_the_pages_of_one_that_ended(self, admin, project, both, linkedin):
        LinkedInConnection.objects.filter(pk=both[1].connection_id).update(
            access_expires_at=timezone.now() - timedelta(minutes=1)
        )
        linkedin.sign_in_as("d2i-new", "222")
        assert "linkedin=connected" in connect(admin, project).url
        assert pages_of(admin, project) == [["CloudPro AI"], ["D2I"]]
        page = LinkedInPage.objects.get(organization_id="222")
        # The same page as before, so its posts and points stay
        assert (page.id, page.is_active, page.tracked_since) == (both[1].id, True, both[1].tracked_since)

    def test_pages_of_a_wrong_first_try_go_away(self, admin, project, linkedin):
        linkedin.pages["999"] = "Private page"
        linkedin.sign_in_as("private", "999")
        connect(admin, project)
        linkedin.sign_in_as("cloudpro", "111")
        assert "linkedin=connected" in sign_in(admin, account_url(project, accounts_of(admin, project)[0])).url
        assert pages_of(admin, project) == [["CloudPro AI"]]

    def test_a_sign_in_that_breaks_off_changes_nothing(self, admin, project, both, linkedin):
        before = list(LinkedInConnection.objects.order_by("id").values_list("access_token", flat=True))
        linkedin.fail("organizationAcls", answer(500, {"message": "Internal"}), times=3)
        url = account_url(project, {"id": both[1].connection_id})
        assert "linkedin=unavailable" in sign_in(admin, url).url
        assert list(LinkedInConnection.objects.order_by("id").values_list("access_token", flat=True)) == before

    def test_accounts_of_other_projects_are_out_of_reach(self, admin, workspace, create_user, project, both):
        other = make_project(workspace, create_user, "OT")
        url = account_url(other, {"id": both[0].connection_id})
        for response in (admin.put(url, {}, format="json"), admin.post(f"{url}sign-in/"), admin.delete(url)):
            assert (response.status_code, response.data["code"]) == (404, "not_found")
        assert LinkedInConnection.objects.exclude(access_token="").count() == 2
