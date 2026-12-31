# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Content leaderboard: linking the LinkedIn post of an approved work item earns its writer points."""

from datetime import datetime, timedelta, timezone

import pytest
from django.db import IntegrityError, transaction

from plane.content_review.leaderboard import week_of
from plane.content_review.models import ContentPost, ContentReview
from plane.db.models import Issue, IssueActivity, IssueAssignee, Project, State

from .test_content_review_app import (
    client_for,
    make_issue,
    make_project,
    make_user,
    read_settings,
    reviews_url,
    state_ids,
)

STEPS = ("In Review", "Ready to Publish", "Changes Requested")
# A Wednesday in Nepal
WEDNESDAY = datetime(2026, 12, 16, 6, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _no_background_tasks(mock_celery):
    yield


@pytest.fixture
def project(db, workspace, create_user):
    return make_project(workspace, create_user, "LB")


@pytest.fixture
def writer(workspace, project):
    return make_user(workspace, project)


def post_url(project, issue):
    return f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/issues/{issue.id}/content-post/"


def linkedin(number):
    return f"https://www.linkedin.com/feed/update/urn:li:activity:{7_400_000_000_000_000_000 + number}/"


def review(issue, score=8, decision="approved", at=WEDNESDAY):
    review = ContentReview.objects.create(project=issue.project, issue=issue, score=score, decision=decision)
    ContentReview.objects.filter(pk=review.pk).update(created_at=at - timedelta(hours=1))
    return review


def move(issue, state="Published", at=WEDNESDAY):
    """What Plane's background job writes when someone moves a work item."""
    state = State.objects.get(project=issue.project, name=state)
    activity = IssueActivity.objects.create(
        project=issue.project, issue=issue, verb="updated", field="state", new_identifier=state.id
    )
    IssueActivity.objects.filter(pk=activity.pk).update(created_at=at)


def published(project, *writers, score=8, at=WEDNESDAY):
    issue = make_issue(project, state="Published", writers=writers)
    review(issue, score=score, at=at)
    move(issue, at=at)
    return issue


def add_link(client, issue, link):
    return client.put(post_url(issue.project, issue), {"link": link}, format="json")


def leaderboard(client, project):
    response = client.get(reviews_url(project, "leaderboard/"))
    assert response.status_code == 200
    return response.data


def save_settings(client, project, **values):
    body = {**state_ids(project, *STEPS), **values}
    return client.put(reviews_url(project, "settings/"), body, format="json")


@pytest.mark.contract
class TestLinkPost:
    @pytest.mark.parametrize("score,points", [(5, 0), (6, 10), (7, 15), (8, 15), (9, 20), (10, 20)])
    def test_points_follow_the_review_score(self, session_client, project, writer, score, points):
        issue = published(project, writer, score=score)

        response = add_link(session_client, issue, linkedin(1))

        assert response.status_code == 200
        assert response.data["is_approved"] is True
        post = response.data["post"]
        assert (post["score"], post["points"], post["link"]) == (score, points, linkedin(1))
        assert str(post["writer_id"]) == str(writer.id)
        assert ContentPost.objects.get().published_at == WEDNESDAY

    def test_points_go_to_the_assignee_whoever_links_the_post(self, workspace, project, writer):
        reviewer = make_user(workspace, project)

        assert add_link(client_for(reviewer), published(project, writer), linkedin(1)).status_code == 200
        assert ContentPost.objects.get().writer == writer

    @pytest.mark.parametrize(
        "link",
        [
            "https://www.linkedin.com/posts/cloudproai_data-share-of-2026-activity-7400000000000000001-aB3d?utm=x",
            "https://linkedin.com/feed/update/urn:li:activity:7400000000000000001",
            "https://np.linkedin.com/feed/update/urn%3Ali%3Aactivity%3A7400000000000000001/?commentUrn=urn:li:share:7411111111111111111",
            "www.linkedin.com/feed/update/urn:li:activity:7400000000000000001/",
            "  HTTPS://WWW.LINKEDIN.COM/feed/update/urn:li:ACTIVITY:7400000000000000001/  ",
        ],
    )
    def test_one_post_can_be_used_only_once(self, session_client, project, writer, link):
        assert add_link(session_client, published(project, writer), linkedin(1)).status_code == 200
        second = published(project, writer)

        response = add_link(session_client, second, link)

        assert (response.status_code, response.data["code"]) == (409, "link_used")
        assert ContentPost.objects.count() == 1

    @pytest.mark.parametrize(
        "link,code",
        [
            ("https://example.com/feed/update/urn:li:activity:7400000000000000001", "not_linkedin"),
            ("https://linkedin.com.evil.com/feed/update/urn:li:activity:7400000000000000001", "not_linkedin"),
            ("https://evillinkedin.com/feed/update/urn:li:activity:7400000000000000001", "not_linkedin"),
            ("https://linkedin.com@evil.com/feed/update/urn:li:activity:7400000000000000001", "not_linkedin"),
            ("https://evil.com\\@linkedin.com/feed/update/urn:li:activity:7400000000000000001", "not_linkedin"),
            (
                "https://evil.com/?x=https://linkedin.com/feed/update/urn:li:activity:7400000000000000001",
                "not_linkedin",
            ),
            ("javascript://linkedin.com/feed/update/urn:li:activity:7400000000000000001", "not_linkedin"),
            ("https://lnkd.in/abc123", "not_linkedin"),
            ("https://www.linkedin.com/company/cloudproai/posts/", "not_a_post"),
            ("https://www.linkedin.com/feed/?updateUrn=urn:li:activity:7400000000000000001", "not_a_post"),
            ("https://www.linkedin.com/posts/our-share-2026-plan", "not_a_post"),
        ],
    )
    def test_other_links_are_refused(self, session_client, project, writer, link, code):
        response = add_link(session_client, published(project, writer), link)

        assert (response.status_code, response.data["code"]) == (400, code)
        assert ContentPost.objects.count() == 0

    def test_link_is_required(self, session_client, project, writer):
        issue = published(project, writer)
        assert add_link(session_client, issue, "").status_code == 400
        assert session_client.put(post_url(project, issue), {}, format="json").status_code == 400

    def test_only_published_and_approved_work_earns_points(self, session_client, project, writer):
        ready = make_issue(project, state="Ready to Publish", writers=[writer])
        review(ready)
        unreviewed = make_issue(project, state="Published", writers=[writer])
        sent_back = published(project, writer)
        ContentReview.objects.create(project=project, issue=sent_back, score=3, decision="changes_requested")

        for issue, code in [(ready, "not_published"), (unreviewed, "not_approved"), (sent_back, "not_approved")]:
            response = add_link(session_client, issue, linkedin(1))
            assert (response.status_code, response.data["code"]) == (409, code)
        assert ContentPost.objects.count() == 0
        assert leaderboard(session_client, project) == {"rows": [], "posts_to_link": []}

    def test_a_piece_has_one_writer(self, session_client, workspace, project, writer):
        nobody, two = published(project), published(project, writer, make_user(workspace, project))

        for issue in (nobody, two):
            response = add_link(session_client, issue, linkedin(1))
            assert (response.status_code, response.data["code"]) == (400, "needs_one_writer")

        IssueAssignee.objects.create(issue=nobody, assignee=writer, project=project)
        assert add_link(session_client, nobody, linkedin(1)).status_code == 200

    def test_a_link_can_be_corrected_without_changing_the_points(self, session_client, workspace, project, writer):
        issue = published(project, writer, score=9)
        add_link(session_client, issue, linkedin(1))
        IssueAssignee.objects.filter(issue=issue).update(assignee=make_user(workspace, project))
        Issue.objects.filter(pk=issue.pk).update(state=State.objects.get(project=project, name="Writing"))

        assert add_link(session_client, issue, linkedin(2)).status_code == 200
        post = ContentPost.objects.get()
        assert (post.link, post.points, post.writer) == (linkedin(2), 20, writer)
        # The first link is free again
        assert add_link(session_client, published(project, writer), linkedin(1)).status_code == 200

    def test_only_admins_remove_a_link(self, session_client, project, writer):
        issue = published(project, writer)
        url = post_url(project, issue)
        assert session_client.delete(url).status_code == 404
        add_link(session_client, issue, linkedin(1))

        assert client_for(writer).delete(url).status_code == 403
        response = session_client.delete(url)
        assert (response.status_code, response.data["post"]) == (200, None)
        assert leaderboard(session_client, project)["rows"] == []
        assert add_link(session_client, issue, linkedin(1)).status_code == 200

    def test_guests_and_outsiders_cannot_link(self, workspace, project, writer):
        issue = published(project, writer)
        for user in (make_user(workspace, project, role=5), make_user(workspace, workspace_role=20)):
            assert add_link(client_for(user), issue, linkedin(1)).status_code == 403
        assert ContentPost.objects.count() == 0

    def test_work_item_must_belong_to_the_project(self, session_client, workspace, project, create_user, writer):
        other = make_project(workspace, create_user, "OT")
        issue = published(project, writer)

        assert session_client.get(post_url(other, issue)).status_code == 404
        assert session_client.put(post_url(other, issue), {"link": linkedin(1)}, format="json").status_code == 404

    def test_restricted_guests_only_see_their_own_work(self, workspace, project, writer):
        guest = client_for(make_user(workspace, project, role=5))
        issue = published(project, writer)

        assert guest.get(post_url(project, issue)).status_code == 403
        Project.objects.filter(pk=project.pk).update(guest_view_all_features=True)
        assert guest.get(post_url(project, issue)).data == {
            "is_approved": True,
            "finds_posts": False,
            "post": None,
        }

    def test_the_first_move_after_the_approval_decides_the_week(self, session_client, project, writer):
        issue = make_issue(project, state="Published", writers=[writer])
        move(issue, at=WEDNESDAY - timedelta(days=30))
        review(issue)
        move(issue, state="Writing", at=WEDNESDAY)
        move(issue, at=WEDNESDAY + timedelta(days=1))
        move(issue, at=WEDNESDAY + timedelta(days=20))

        add_link(session_client, issue, linkedin(1))

        assert ContentPost.objects.get().published_at == WEDNESDAY + timedelta(days=1)

    @pytest.mark.parametrize("completed_after", [timedelta(days=2), timedelta(days=-2)])
    def test_the_completion_decides_the_week_without_an_activity(
        self, session_client, project, writer, completed_after
    ):
        issue = make_issue(project, state="Published", writers=[writer])
        review(issue)
        approved_at = WEDNESDAY - timedelta(hours=1)
        Issue.objects.filter(pk=issue.pk).update(completed_at=approved_at + completed_after)

        add_link(session_client, issue, linkedin(1))

        # work is never published before its approval
        assert ContentPost.objects.get().published_at == max(approved_at, approved_at + completed_after)

    def test_work_without_any_date_counts_as_published_now(self, session_client, project, writer):
        issue = make_issue(project, state="Published", writers=[writer])
        review(issue)
        Issue.objects.filter(pk=issue.pk).update(completed_at=None)
        before = datetime.now(timezone.utc)

        add_link(session_client, issue, linkedin(1))

        assert before <= ContentPost.objects.get().published_at <= datetime.now(timezone.utc)

    def test_the_database_refuses_a_second_post(self, project, writer):
        issue, other = published(project, writer), published(project, writer)
        fields = {
            "project": project,
            "review": issue.content_reviews.get(),
            "published_at": WEDNESDAY,
            "link": linkedin(1),
            "points": 10,
            "weekly_limit": 5,
        }
        ContentPost.objects.create(issue=issue, link_key="activity:1", **fields)
        for issue_and_key in ({"issue": issue, "link_key": "activity:2"}, {"issue": other, "link_key": "activity:1"}):
            with pytest.raises(IntegrityError), transaction.atomic():
                ContentPost.objects.create(**issue_and_key, **fields)


@pytest.mark.contract
class TestLeaderboard:
    def test_ranking_and_where_the_points_came_from(self, session_client, workspace, project, writer):
        asha, bikash = writer, make_user(workspace, project)
        first = published(project, asha, score=9)
        second = published(project, asha, score=6, at=WEDNESDAY + timedelta(days=1))
        for number, issue in enumerate([published(project, bikash, score=8), first, second]):
            add_link(session_client, issue, linkedin(number))

        rows = leaderboard(session_client, project)["rows"]

        assert [(row["rank"], row["user_id"], row["total"]) for row in rows] == [(1, asha.id, 30), (2, bikash.id, 15)]
        assert rows[0]["points"] == {"content": 30, "impressions": None, "engagement": None, "leads": None}
        assert rows[0]["average_score"] == 7.5
        # Newest first
        assert [(post["issue_id"], post["score"], post["points"]) for post in rows[0]["posts"]] == [
            (second.id, 6, 10),
            (first.id, 9, 20),
        ]
        assert rows[0]["posts"][1]["link"] == linkedin(1)
        assert rows[0]["posts"][1]["issue_sequence_id"] == first.sequence_id

    def test_the_sixth_post_of_a_week_earns_nothing(self, session_client, project, writer):
        issues = [published(project, writer, at=WEDNESDAY + timedelta(hours=hour)) for hour in range(6)]
        next_week = published(project, writer, at=WEDNESDAY + timedelta(days=7))
        # Linked in another order than they were published: only the publishing order counts
        for number, issue in enumerate([issues[5], next_week, *issues[:5]]):
            add_link(session_client, issue, linkedin(number))

        [row] = leaderboard(session_client, project)["rows"]

        assert row["total"] == 6 * 15
        assert len(row["posts"]) == 7
        assert [post["issue_id"] for post in row["posts"] if post["is_over_limit"]] == [issues[5].id]

    def test_a_removed_post_makes_room_for_the_next_one(self, session_client, project, writer):
        issues = [published(project, writer, at=WEDNESDAY + timedelta(hours=hour)) for hour in range(6)]
        for number, issue in enumerate(issues):
            add_link(session_client, issue, linkedin(number))
        session_client.delete(post_url(project, issues[0]))

        [row] = leaderboard(session_client, project)["rows"]

        assert row["total"] == 5 * 15
        assert not any(post["is_over_limit"] for post in row["posts"])

    def test_weeks_start_on_monday_in_nepal(self):
        # Midnight in Nepal is 18:15 the day before in UTC
        sunday = datetime(2026, 12, 20, 18, 14, 59, tzinfo=timezone.utc)
        assert str(week_of(sunday)) == "2026-12-14"
        assert str(week_of(sunday + timedelta(seconds=1))) == "2026-12-21"

    def test_ties_are_decided_by_the_average_score(self, session_client, workspace, project, writer):
        low, high, same = writer, make_user(workspace, project), make_user(workspace, project)
        last = make_user(workspace, project)
        for number, (user, score) in enumerate([(low, 7), (high, 8), (same, 8), (last, 6)]):
            add_link(session_client, published(project, user, score=score), linkedin(number))

        rows = leaderboard(session_client, project)["rows"]

        assert [row["rank"] for row in rows] == [1, 1, 3, 4]
        assert {rows[0]["user_id"], rows[1]["user_id"]} == {high.id, same.id}
        assert [row["user_id"] for row in rows[2:]] == [low.id, last.id]

    def test_new_rules_do_not_change_earned_points(self, session_client, project, writer):
        old = [published(project, writer, at=WEDNESDAY + timedelta(hours=hour)) for hour in range(2)]
        for number, issue in enumerate(old):
            add_link(session_client, issue, linkedin(number))
        points = [1, 2, 3, 4, 5, 6, 7, 100, 9, 10]
        assert save_settings(session_client, project, score_points=points, weekly_limit=1).status_code == 200

        for number, days in enumerate([7, 8]):
            add_link(
                session_client, published(project, writer, at=WEDNESDAY + timedelta(days=days)), linkedin(10 + number)
            )

        [row] = leaderboard(session_client, project)["rows"]
        assert [post["points"] for post in row["posts"]] == [0, 100, 15, 15]

    def test_archived_work_keeps_its_points_and_deleted_work_does_not(self, session_client, project, writer):
        archived, deleted = published(project, writer), published(project, writer, score=9)
        for number, issue in enumerate([archived, deleted]):
            add_link(session_client, issue, linkedin(number))
        Issue.objects.filter(pk=archived.pk).update(archived_at=WEDNESDAY.date())
        Issue.objects.filter(pk=deleted.pk).update(deleted_at=WEDNESDAY)

        [row] = leaderboard(session_client, project)["rows"]
        assert (row["total"], len(row["posts"])) == (15, 1)

    def test_posts_waiting_for_a_link(self, session_client, project, writer):
        linked, waiting = published(project, writer), published(project, writer)
        add_link(session_client, linked, linkedin(1))
        make_issue(project, state="Published", writers=[writer])

        [item] = leaderboard(session_client, project)["posts_to_link"]

        assert (item["issue_id"], item["issue_sequence_id"]) == (waiting.id, waiting.sequence_id)
        assert item["writer_ids"] == [writer.id]

    @pytest.mark.parametrize("role", [20, 15, 5])
    def test_everyone_in_the_project_sees_it(self, session_client, workspace, project, writer, role):
        add_link(session_client, published(project, writer), linkedin(1))
        published(project, writer)

        data = leaderboard(client_for(make_user(workspace, project, role=role)), project)

        assert data["rows"][0]["total"] == 15
        # Guests who may not see all work do not learn what others are working on
        is_restricted = role == 5
        [post] = data["rows"][0]["posts"]
        assert (post["issue_name"], post["link"]) == (None if is_restricted else "Blog", linkedin(1))
        assert len(data["posts_to_link"]) == (0 if is_restricted else 1)

    def test_outsiders_do_not_see_it(self, workspace, project):
        outsider = client_for(make_user(workspace, workspace_role=20))
        assert outsider.get(reviews_url(project, "leaderboard/")).status_code == 403

    def test_projects_are_ranked_apart(self, session_client, workspace, project, create_user, writer):
        other = make_project(workspace, create_user, "OT")
        add_link(session_client, published(other, writer), linkedin(1))
        assert leaderboard(session_client, project)["rows"] == []


@pytest.mark.contract
class TestLeaderboardSettings:
    def test_published_is_matched_by_name_until_an_admin_chooses(self, session_client, project):
        ids = {state.name: str(state.id) for state in State.objects.filter(project=project)}
        assert read_settings(session_client, project)["published"] == ids["Published"]

        # The first save without a choice keeps it
        assert save_settings(session_client, project).status_code == 200
        assert read_settings(session_client, project)["published"] == ids["Published"]

        assert save_settings(session_client, project, published=ids["Writing"]).status_code == 200
        save_settings(session_client, project)
        assert read_settings(session_client, project)["published"] == ids["Writing"]

    def test_deleting_the_published_state_pauses_the_links(self, session_client, project, writer):
        save_settings(session_client, project)
        issue = published(project, writer)
        State.objects.filter(project=project, name="Published").delete()

        settings = read_settings(session_client, project)
        assert settings["published"] is None
        # Reviews go on without it
        assert None not in (settings["in_review"], settings["ready_to_publish"], settings["changes_requested"])
        assert add_link(session_client, issue, linkedin(1)).data["code"] == "not_published"
        assert leaderboard(session_client, project)["posts_to_link"] == []

    def test_reviews_work_without_a_published_state(self, session_client, workspace, create_user):
        states = {"In Review": "started", "Changes Requested": "started", "Ready to Publish": "started"}
        project = make_project(workspace, create_user, "NP", states)

        assert read_settings(session_client, project)["published"] is None
        assert session_client.get(reviews_url(project, "queue/")).status_code == 200
        assert leaderboard(session_client, project) == {"rows": [], "posts_to_link": []}

    @pytest.mark.parametrize("name", ["In Review", "Changes Requested", "Cancelled"])
    def test_unusable_published_states_are_refused(self, session_client, project, name):
        state = State.objects.get(project=project, name=name)
        response = save_settings(session_client, project, published=str(state.id))
        assert (response.status_code, response.data["code"]) == (400, "invalid_state")

    @pytest.mark.parametrize(
        "rules",
        [
            {"score_points": [1] * 9},
            {"score_points": [1] * 11},
            {"score_points": [-1] * 10},
            {"score_points": [1.5] * 10},
            {"score_points": "ten"},
            {"weekly_limit": 0},
            {"refresh_hour": -1},
            {"refresh_hour": 24},
            {"refresh_hour": "9:30"},
        ],
    )
    def test_unusable_rules_are_refused(self, session_client, project, rules):
        assert save_settings(session_client, project, **rules).status_code == 400
        assert read_settings(session_client, project)["is_saved"] is False

    def test_only_admins_change_the_rules(self, project, writer):
        assert save_settings(client_for(writer), project, weekly_limit=50).status_code == 403
