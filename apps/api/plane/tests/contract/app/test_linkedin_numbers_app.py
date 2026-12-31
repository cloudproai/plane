# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# The stand-ins are fixtures, so tests import them and then have arguments with the same names
# ruff: noqa: F401, F811

"""Finding posts on the LinkedIn pages, connecting them to work items, and the points for their numbers."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone as datetime_timezone
from unittest.mock import patch

import pytest
from django.utils import timezone

from plane.content_review import linkedin_sync
from plane.content_review.linkedin_points import last_refresh, points_for
from plane.content_review.models import ContentPost, ContentReview, LinkedInConnection, LinkedInPage, LinkedInPost
from plane.content_review.states import read_review_settings
from plane.db.models import IssueComment, Page

from .content_fakes import answer, linkedin, no_network
from .test_content_leaderboard_app import leaderboard, post_url, save_settings
from .test_content_post_editor_app import save
from .test_content_review_app import (
    client_for,
    link,
    make_issue,
    make_page,
    make_project,
    make_user,
    page_url,
    reviews_url,
)
from .test_linkedin_publishing_app import accounts_of, admin, choose_pages, connect, page

TEXT = "We moved forty customers to the cloud last year and wrote down what went wrong each time"
OTHER = "Our interns tell you how they learned to read a cloud bill in only two short weeks"


@pytest.fixture(autouse=True)
def _no_background_tasks(mock_celery):
    yield mock_celery


@pytest.fixture
def project(db, workspace, create_user):
    return make_project(workspace, create_user, "NU")


@pytest.fixture
def writer(workspace, project):
    return make_user(workspace, project)


@pytest.fixture
def reader(create_user):
    """The same admin as `admin`, but without a session, which would expire when the clock moves."""
    return client_for(create_user)


@pytest.fixture
def clock():
    """The time, which tests can move forward."""

    class Clock:
        now = timezone.now()

        def move(self, **duration):
            self.now += timedelta(**duration)

    clock = Clock()
    with patch("django.utils.timezone.now", lambda: clock.now):
        yield clock


def published(project, writer, text=TEXT, state="Published", score=8):
    """Work whose post was approved in the editor and then published by hand."""
    issue = make_issue(project, state="Writing", writers=[writer])
    version = save(client_for(writer), issue, text=text).data["version"] if text else ""
    review = ContentReview.objects.create(
        project=project, issue=issue, score=score, decision="approved", post_version=version
    )
    ContentReview.objects.filter(pk=review.pk).update(created_at=timezone.now() - timedelta(minutes=5))
    issue.state = project.project_state.get(name=state)
    issue.save()
    return issue


def sync():
    linkedin_sync.sync(LinkedInConnection.objects.first().project_id)


def counts(impressions=0, likes=0, comments=0, shares=0):
    return {"impressions": impressions, "likes": likes, "comments": comments, "shares": shares}


@pytest.mark.contract
class TestPoints:
    @pytest.mark.parametrize(
        "impressions,points",
        [
            (0, 0),
            (99, 0),
            (100, 5),
            (499, 5),
            (500, 10),
            (999, 10),
            (1000, 20),
            (2499, 20),
            (2500, 35),
            (4999, 35),
            (5000, 50),
            (90000, 50),
        ],
    )
    def test_impressions(self, project, impressions, points):
        assert points_for(counts(impressions), read_review_settings(project.id)) == (points, 0)

    @pytest.mark.parametrize(
        "impressions,interactions,points",
        [
            (1000, 19, 0),
            (1000, 20, 5),
            (1000, 39, 5),
            (1000, 40, 10),
            (1000, 59, 10),
            (1000, 60, 15),
            (99, 99, 0),
            (100, 6, 15),
            (1200, 50, 10),
        ],
    )
    def test_engagement(self, project, impressions, interactions, points):
        numbers = counts(impressions, likes=interactions - 2, comments=1, shares=1)
        assert points_for(numbers, read_review_settings(project.id))[1] == points

    @pytest.mark.parametrize(
        "hour,now,refresh",
        [
            # 9:00 in Nepal is 3:15 UTC
            (9, "2026-12-23T03:15:00", "2026-12-23T03:15:00"),
            (9, "2026-12-23T03:14:59", "2026-12-22T03:15:00"),
            (9, "2026-12-23T20:00:00", "2026-12-23T03:15:00"),
            # Midnight in Nepal is 18:15 UTC, on the day before
            (0, "2026-12-23T18:15:00", "2026-12-23T18:15:00"),
            (0, "2026-12-23T18:14:59", "2026-12-22T18:15:00"),
            (23, "2026-12-23T17:15:00", "2026-12-23T17:15:00"),
        ],
    )
    def test_the_board_changes_at_the_chosen_hour_in_nepal(self, project, hour, now, refresh):
        now, refresh = (datetime.fromisoformat(value).replace(tzinfo=datetime_timezone.utc) for value in (now, refresh))
        settings = read_review_settings(project.id)
        assert settings.refresh_hour == 9
        assert last_refresh(replace(settings, refresh_hour=hour), now) == refresh


@pytest.mark.contract
class TestNumbers:
    def test_a_post_from_the_first_day_to_the_final_points(self, reader, project, writer, page, linkedin, clock):
        """The example of the plan: a score of 8, 1,200 impressions and 50 interactions earn 45 points."""
        published(project, writer)
        urn = linkedin.add_post(TEXT, clock.now, impressions=600, likes=6, comments=3, shares=3)
        sync()

        def row():
            clock.move(days=1)  # past the next 9:00
            return leaderboard(reader, project)["rows"][0]

        # Connected, but nothing is measured before 24 hours
        assert LinkedInPost.objects.get().day1_read_at is None
        clock.move(hours=23)
        sync()
        assert LinkedInPost.objects.get().day1_read_at is None
        clock.move(hours=1)
        sync()
        post = LinkedInPost.objects.get()
        assert (post.day1_counts["impressions"], post.day1_impression_points, post.day1_engagement_points) == (
            600,
            10,
            5,
        )

        first = row()
        assert first["points"] == {"content": 15, "impressions": 10, "engagement": 5, "leads": None}
        assert first["posts"][0]["numbers_status"] == "provisional"

        # The first numbers stay as they are until day 7
        linkedin.count(urn, impressions=1200, likes=30, comments=10, shares=10)
        sync()
        assert LinkedInPost.objects.get().day1_counts["impressions"] == 600

        clock.move(days=5)
        sync()
        final = row()
        assert final["points"] == {"content": 15, "impressions": 20, "engagement": 10, "leads": None}
        assert (final["total"], final["posts"][0]["numbers_status"]) == (45, "final")
        assert final["posts"][0]["counts"]["impressions"] == 1200
        assert final["posts"][0]["numbers_late"] is False

        # Final means final, whatever LinkedIn or the settings say later
        linkedin.count(urn, impressions=90_000, likes=9_000)
        clock.move(days=1)
        sync()
        assert row()["total"] == 45

    def test_numbers_count_from_the_next_morning_on(self, reader, project, writer, page, linkedin):
        published(project, writer)
        linkedin.add_post(TEXT, timezone.now(), impressions=5000)
        sync()
        LinkedInPost.objects.update(day7_read_at=timezone.now(), day7_impression_points=50, day7_engagement_points=0)
        refresh = last_refresh(read_review_settings(project.id))
        for read_at, points in ((refresh, 50), (refresh + timedelta(seconds=1), None)):
            LinkedInPost.objects.update(day7_read_at=read_at)
            assert leaderboard(reader, project)["rows"][0]["points"]["impressions"] == points

    @pytest.mark.parametrize(
        "hour,shown_at",
        [
            # It is 10:00 in Nepal. The numbers from 8:50 are on the board, and the ones from 9:50 come next.
            (9, "2026-12-24T03:15:00"),
            # What is on the board stays there until the new time
            (18, "2026-12-23T12:15:00"),
            # The new time is over already, so the change itself shows them
            (10, "2026-12-23T04:15:00"),
        ],
    )
    def test_another_hour_never_takes_numbers_off_the_board(
        self, reader, project, writer, page, linkedin, clock, hour, shown_at
    ):
        def at(text):
            return datetime.fromisoformat(text).replace(tzinfo=datetime_timezone.utc)

        def shown(issue):
            [row] = leaderboard(reader, project)["rows"]
            return next(post["impression_points"] for post in row["posts"] if str(post["issue_id"]) == str(issue.id))

        clock.now = at("2026-12-23T04:15:00")
        # Without this, the page was connected today, and posts from long before that have no points
        LinkedInPage.objects.update(tracked_since=clock.now)
        early, late = published(project, writer), published(project, writer, text=OTHER)
        for text in (TEXT, OTHER):
            linkedin.add_post(text, clock.now)
        sync()
        for text, read_at in ((TEXT, "2026-12-23T03:05:00"), (OTHER, "2026-12-23T04:05:00")):
            LinkedInPost.objects.filter(text=text).update(
                day1_read_at=at(read_at), day1_impression_points=20, day1_engagement_points=0
            )
        assert (shown(early), shown(late)) == (20, None)

        assert save_settings(reader, project, refresh_hour=hour).data["refresh_hour"] == hour
        clock.now = max(clock.now, at(shown_at) - timedelta(seconds=1))
        assert shown(early) == 20
        assert shown(late) == (20 if clock.now >= at(shown_at) else None)
        clock.now = max(clock.now, at(shown_at))
        assert (shown(early), shown(late)) == (20, 20)

    def test_a_post_that_nobody_saw_has_zero(self, admin, project, page, linkedin, clock):
        linkedin.add_post(TEXT, clock.now)
        sync()
        clock.move(days=7)
        sync()
        post = LinkedInPost.objects.get()
        assert (post.day7_counts, post.day7_impression_points) == (counts(), 0)
        # The first numbers would be a week late, so they are left out
        assert post.day1_read_at is None

    def test_numbers_that_disappear_are_not_taken_for_zero(self, reader, project, page, linkedin, clock):
        urn = linkedin.add_post(TEXT, clock.now, impressions=500)
        sync()
        clock.move(days=1)
        sync()
        found = linkedin.counts.pop(urn)
        clock.move(days=6)
        sync()
        assert LinkedInPost.objects.get().day7_read_at is None
        assert "no numbers" in accounts_of(reader, project)[0]["last_error"]
        linkedin.counts[urn] = found
        clock.move(hours=1)
        sync()
        assert LinkedInPost.objects.get().day7_impression_points == 10
        assert accounts_of(reader, project)[0]["last_error"] == ""

    def test_a_failed_read_is_shown_and_repeated(self, reader, project, page, linkedin, clock):
        linkedin.add_post(TEXT, clock.now, impressions=500)
        sync()
        clock.move(days=1)
        linkedin.fail("organizationalEntityShareStatistics", answer(500, {"message": "Internal"}), times=2)
        sync()
        assert LinkedInPost.objects.get().day1_read_at is None
        [data] = accounts_of(reader, project)
        assert data["last_error"] == "CloudPro AI: Internal"
        clock.move(hours=1)
        sync()
        assert LinkedInPost.objects.get().day1_counts["impressions"] == 500

    def test_after_a_gap_numbers_are_late_but_not_lost(self, reader, project, writer, page, linkedin, clock):
        published(project, writer)
        linkedin.add_post(TEXT, clock.now, impressions=500)
        sync()
        clock.move(days=9)
        sync()
        clock.move(days=1)
        [post] = leaderboard(reader, project)["rows"][0]["posts"]
        assert (post["numbers_status"], post["numbers_late"], post["impression_points"]) == ("final", True, 10)

    def test_posts_from_before_the_connection_are_not_measured(self, reader, project, writer, page, linkedin, clock):
        published(project, writer)
        ContentReview.objects.update(created_at=clock.now - timedelta(days=9))
        linkedin.add_post(TEXT, clock.now - timedelta(days=8), impressions=5000)
        sync()
        [post] = leaderboard(reader, project)["rows"][0]["posts"]
        assert (post["numbers_status"], post["impression_points"]) == ("not_measured", None)
        assert not linkedin.made("GET", "Statistics")

    def test_both_kinds_of_posts_are_measured(self, project, page, linkedin, clock):
        linkedin.add_post(TEXT, clock.now, impressions=100)
        linkedin.add_post(OTHER, clock.now, kind="ugcPost", impressions=500)
        sync()
        clock.move(days=1)
        sync()
        assert set(LinkedInPost.objects.values_list("day1_impression_points", flat=True)) == {5, 10}

    def test_two_pages_stay_far_below_the_daily_limit(self, admin, project, page, linkedin, clock):
        choose_pages(admin, project, "CloudPro AI", "D2I")
        for day in range(8):
            linkedin.add_post(f"{TEXT} {day}", clock.now - timedelta(hours=day))
        linkedin.calls.clear()
        clock.now = clock.now.replace(hour=0, minute=5) + timedelta(days=1)
        for _ in range(24):
            sync()
            clock.move(hours=1)
        assert len(linkedin.calls) < 70
        assert LinkedInConnection.objects.get().calls_made == len(linkedin.calls)

    def test_the_daily_limit_is_never_passed(self, project, page, linkedin):
        LinkedInConnection.objects.update(calls_on=timezone.now().date(), calls_made=95)
        sync()
        assert not linkedin.calls
        assert "calls" in LinkedInConnection.objects.get().last_error

    def test_an_expired_connection_is_reported(self, reader, project, page, linkedin):
        linkedin.fail("/rest/", answer(401, {"message": "Expired token"}))
        sync()
        assert accounts_of(reader, project)[0]["last_error"] == "Expired token"

    def test_a_token_is_renewed_when_linkedin_allows_it(self, admin, project, linkedin, clock):
        linkedin.refresh_token = "refresh-1"
        connect(admin, project)
        clock.move(days=54)
        sync()
        connection = LinkedInConnection.objects.get()
        assert connection.access_expires_at > clock.now + timedelta(days=59)
        assert "refresh-1" not in connection.refresh_token

    def test_old_numbers_are_deleted_and_points_stay(self, reader, project, writer, page, linkedin, clock):
        published(project, writer)
        linkedin.add_post(TEXT, clock.now, impressions=1200, likes=50)
        sync()
        clock.move(days=7)
        sync()
        clock.move(days=174)
        linkedin_sync.delete_old_numbers()
        post = LinkedInPost.objects.get()
        assert (post.text, post.day7_counts) == ("", None)
        assert leaderboard(reader, project)["rows"][0]["total"] == 45


@pytest.mark.contract
class TestMatch:
    def test_a_clear_match_is_connected_with_a_comment(self, create_user, project, writer, page, linkedin):
        issue = published(project, writer)
        linkedin.add_post(OTHER, timezone.now())
        urn = linkedin.add_post(f"{TEXT}!", timezone.now())
        sync()
        post = ContentPost.objects.get()
        assert (post.issue, post.page_post.urn, post.writer) == (issue, urn, writer)
        # LinkedIn's date, not the one of the work item
        assert post.published_at == post.page_post.published_at
        comment = IssueComment.objects.get(issue=issue)
        assert urn in comment.comment_html and comment.actor == create_user
        sync()
        assert IssueComment.objects.count() == ContentPost.objects.count() == 1

    def test_the_draft_can_be_a_plane_page(self, project, writer, page, linkedin):
        issue = published(project, writer, text="")
        draft = make_page(project, writer)
        Page.objects.filter(pk=draft.pk).update(description_stripped=f"Notes first. {TEXT} And an older idea.")
        link(issue, page_url(project, draft))
        linkedin.add_post(TEXT, timezone.now())
        sync()
        assert ContentPost.objects.get().issue == issue

    def test_two_similar_pieces_are_left_to_a_person(self, admin, project, writer, page, linkedin):
        first, second = published(project, writer), published(project, writer, text=f"{TEXT} again")
        linkedin.add_post(TEXT, timezone.now())
        sync()
        assert not ContentPost.objects.exists()

        [choice] = admin.get(f"{post_url(project, second)}choices/").data
        assert (choice["text"], choice["page_name"]) == (TEXT, "CloudPro AI")
        body = {"page_post_id": str(choice["id"])}
        assert admin.put(post_url(project, second), body, format="json").data["post"]["is_connected"] is True
        assert ContentPost.objects.get().issue == second
        # Nobody else can use it now
        assert admin.get(f"{post_url(project, first)}choices/").data == []
        assert admin.put(post_url(project, first), body, format="json").data["code"] == "link_used"

    def test_a_similar_piece_that_is_not_out_yet_is_a_doubt_too(self, project, writer, page, linkedin):
        published(project, writer)
        published(project, writer, state="Ready to Publish")
        linkedin.add_post(TEXT, timezone.now())
        sync()
        assert not ContentPost.objects.exists()

    def test_writers_know_whether_plane_looks_for_their_post(self, admin, project, writer, page):
        issue = make_issue(project, state="Published", writers=[writer])
        assert admin.get(post_url(project, issue)).data["finds_posts"] is True
        LinkedInPage.objects.update(is_active=False)
        assert admin.get(post_url(project, issue)).data["finds_posts"] is False
        LinkedInPage.objects.update(is_active=True)
        LinkedInConnection.objects.update(access_token="")
        assert admin.get(post_url(project, issue)).data["finds_posts"] is False

    def test_the_same_text_on_both_pages_is_left_to_a_person(self, admin, project, writer, page, linkedin):
        choose_pages(admin, project, "CloudPro AI", "D2I")
        published(project, writer)
        linkedin.add_post(TEXT, timezone.now())
        linkedin.add_post(TEXT, timezone.now(), page_id="222")
        sync()
        assert not ContentPost.objects.exists()

    @pytest.mark.parametrize(
        "text",
        [
            "Read this now",
            "We moved forty customers to the cloud. Then it rained, so everybody went home and had a nice cup of tea",
        ],
    )
    def test_a_weak_match_is_not_a_match(self, project, writer, page, linkedin, text):
        published(project, writer)
        linkedin.add_post(text, timezone.now())
        sync()
        assert not ContentPost.objects.exists()

    def test_older_posts_and_unapproved_work_are_left_alone(self, admin, project, writer, page, linkedin):
        issue = published(project, writer)
        linkedin.add_post(TEXT, timezone.now() - timedelta(hours=1))
        sync()
        assert not ContentPost.objects.exists()
        linkedin.add_post(TEXT, timezone.now())
        ContentReview.objects.filter(issue=issue).update(decision="changes_requested")
        sync()
        assert not ContentPost.objects.exists()

    def test_work_without_one_writer_waits(self, workspace, project, writer, page, linkedin):
        issue = published(project, writer)
        issue.issue_assignee.all().delete()
        linkedin.add_post(TEXT, timezone.now())
        sync()
        assert not ContentPost.objects.exists()

    def test_a_pasted_link_is_connected_by_its_id(self, admin, project, writer, page, linkedin):
        issue = published(project, writer, text="Something else entirely")
        urn = linkedin.add_post(TEXT, timezone.now())
        url = f"https://www.linkedin.com/feed/update/{urn}/"
        assert admin.put(post_url(project, issue), {"link": url}, format="json").data["post"]["is_connected"] is False
        sync()
        assert ContentPost.objects.get().page_post.urn == urn

    def test_a_pasted_activity_link_is_connected_by_its_text(self, admin, project, writer, page, linkedin):
        issue = published(project, writer)
        url = "https://www.linkedin.com/feed/update/urn:li:activity:7300000000000000001/"
        admin.put(post_url(project, issue), {"link": url}, format="json")
        linkedin.add_post(TEXT, timezone.now())
        sync()
        post = ContentPost.objects.get()
        assert post.page_post is not None
        assert post.link == url
        # The link is there already, so it needs no comment
        assert not IssueComment.objects.exists()

    def test_admins_correct_a_wrong_match_and_the_points_move(self, reader, admin, project, writer, page, linkedin):
        issue = published(project, writer)
        linkedin.add_post(TEXT, timezone.now())
        linkedin.add_post(OTHER, timezone.now())
        sync()
        right = LinkedInPost.objects.get(text=OTHER)
        LinkedInPost.objects.filter(pk=right.pk).update(
            day7_read_at=last_refresh(read_review_settings(project.id)),
            day7_impression_points=35,
            day7_engagement_points=10,
        )
        body = {"page_post_id": str(right.id)}

        assert client_for(writer).put(post_url(project, issue), body, format="json").data["code"] == "only_admins"
        assert admin.put(post_url(project, issue), body, format="json").status_code == 200

        row = leaderboard(reader, project)["rows"][0]
        assert (row["points"]["impressions"], row["posts"][0]["link"].split("/")[-2]) == (35, right.urn)
        [free] = reader.get(reviews_url(project, "connections/")).data["linkedin"]["unconnected_posts"]
        assert free["text"] == TEXT

    def test_what_an_admin_took_apart_stays_apart(self, admin, project, writer, page, linkedin):
        issue = published(project, writer)
        linkedin.add_post(TEXT, timezone.now())
        sync()
        assert admin.delete(post_url(project, issue)).status_code == 200
        sync()
        assert not ContentPost.objects.exists()
        # But a person can still choose it again
        [choice] = admin.get(f"{post_url(project, issue)}choices/").data
        body = {"page_post_id": str(choice["id"])}
        assert admin.put(post_url(project, issue), body, format="json").status_code == 200

    def test_posts_of_other_projects_cannot_be_used(
        self, admin, workspace, create_user, project, writer, page, linkedin
    ):
        linkedin.add_post(TEXT, timezone.now())
        sync()
        other = make_project(workspace, create_user, "OT")
        issue = published(other, make_user(workspace, other))
        body = {"page_post_id": str(LinkedInPost.objects.get().id)}
        assert admin.put(post_url(other, issue), body, format="json").status_code == 404
