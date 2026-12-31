# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# The stand-ins are fixtures, so tests import them and then have arguments with the same names
# ruff: noqa: F401, F811

"""Leads from Zoho CRM on the leaderboard. Zoho is a stand-in."""

from datetime import datetime, timezone
from unittest.mock import patch

import pytest
import requests

from plane.content_review import tasks, zoho as zoho_module
from plane.content_review.models import ContentLead, ZohoConnection

from .content_fakes import answer, no_network, zoho
from .test_content_leaderboard_app import add_link, leaderboard, linkedin, published, save_settings
from .test_content_review_app import client_for, make_project, make_user, reviews_url

KEYS = {"region": "in", "client_id": "app", "client_secret": "s3cret", "code": "1000.code"}


@pytest.fixture(autouse=True)
def _no_background_tasks(mock_celery):
    yield mock_celery


@pytest.fixture
def project(db, workspace, create_user):
    return make_project(workspace, create_user, "ZO")


def make_named(workspace, project, name, **options):
    user = make_user(workspace, project, **options)
    user.display_name = user.first_name = name
    user.save()
    return user


@pytest.fixture
def intern(workspace, project):
    return make_named(workspace, project, "Asha")


def connect(client, project, **values):
    return client.put(reviews_url(project, "zoho/"), {**KEYS, **values}, format="json")


@pytest.fixture
def connected(session_client, project, zoho):
    assert connect(session_client, project).status_code == 200
    zoho.calls.clear()
    return zoho


def sync():
    zoho_module.sync(ZohoConnection.objects.get())


def info(client, project):
    return client.get(reviews_url(project, "connections/")).data["zoho"]


@pytest.mark.contract
class TestConnectZoho:
    def test_the_code_becomes_a_permanent_connection(self, session_client, project, zoho):
        response = connect(session_client, project)

        assert response.data["zoho"]["is_connected"] is True
        connection = ZohoConnection.objects.get()
        for value in (connection.client_secret, connection.refresh_token):
            assert value and "s3cret" not in value and "zoho-refresh" not in value
        assert "s3cret" not in str(response.data) and "zoho-refresh" not in str(response.data)
        [call] = zoho.calls
        assert call["url"] == "https://accounts.zoho.in/oauth/v2/token"
        # Secrets in an address end up in logs
        assert call["params"] is None and call["data"]["client_secret"] == "s3cret"

    def test_a_code_that_zoho_refuses(self, session_client, project, zoho):
        zoho.failure = answer(200, {"error": "invalid_code"})
        response = connect(session_client, project)
        assert (response.status_code, response.data["code"]) == (400, "zoho_refused")
        assert not ZohoConnection.objects.exists()

    def test_only_admins(self, workspace, project, intern):
        client = client_for(intern)
        assert connect(client, project).status_code == 403
        assert client.delete(reviews_url(project, "zoho/")).status_code == 403

    def test_disconnecting_forgets_the_secrets_and_keeps_the_leads(self, session_client, project, connected, intern):
        connected.add("1", "Asha")
        sync()
        assert session_client.delete(reviews_url(project, "zoho/")).data["zoho"]["is_connected"] is False
        connection = ZohoConnection.objects.get()
        assert (connection.client_secret, connection.refresh_token) == ("", "")
        assert leaderboard(session_client, project)["rows"][0]["total"] == 10

    def test_the_token_only_goes_to_zoho(self, connected):
        evil = answer(200, {"access_token": "zoho-1", "api_domain": "https://www.zohoapis.in.evil.com"})
        connected.failure = evil
        sync()
        assert len(connected.calls) == 1
        assert "unknown address" in ZohoConnection.objects.get().last_error


@pytest.mark.contract
class TestLeads:
    def test_a_booked_call_earns_10_and_a_held_one_50_in_total(self, session_client, project, connected, intern):
        lead = connected.add("1", "Asha")
        sync()
        assert leaderboard(session_client, project)["rows"][0]["points"]["leads"] == 10

        lead["Discovery_call"] = "Held"
        sync()
        [row] = leaderboard(session_client, project)["rows"]
        assert (str(row["user_id"]), row["points"]["leads"], row["total"]) == (str(intern.id), 50, 50)
        assert (row["leads"][0]["company"], row["leads"][0]["stage"]) == ("Company 1", "held")

    def test_points_stay_whatever_happens_in_zoho_later(self, workspace, session_client, project, connected, intern):
        make_named(workspace, project, "Bina")
        lead = connected.add("1", "Asha", call="Held")
        sync()
        lead.update(Verified_for_leaderboard=False, Sourced_by="Bina", Discovery_call="Booked")
        sync()
        lead.update(Verified_for_leaderboard=True)
        sync()
        connected.leads.clear()
        sync()
        [row] = leaderboard(session_client, project)["rows"]
        assert (str(row["user_id"]), row["total"]) == (str(intern.id), 50)

    @pytest.mark.parametrize("values", [{"verified": False}, {"verified": None}, {"call": None}, {"call": "Planned"}])
    def test_other_leads_do_not_count(self, connected, intern, values):
        connected.add("1", "Asha", **values)
        sync()
        assert not ContentLead.objects.exists()

    def test_a_company_counts_once_for_the_oldest_lead(self, workspace, session_client, project, connected, intern):
        make_named(workspace, project, "Bina")
        # Zoho sends the newest lead first
        connected.add("1002", "Bina", call="Held", company=" ACME Pvt Ltd")
        connected.add("999", "Asha", company="Acme Pvt. Ltd.")
        connected.add("1001", "Bina", company="Acme Bank")
        sync()
        sync()
        connected.add("1003", "Bina", company="acme pvt ltd")
        sync()
        assert {lead.zoho_id: lead.points for lead in ContentLead.objects.all()} == {"999": 10, "1001": 10}
        rows = leaderboard(session_client, project)["rows"]
        assert sorted(row["points"]["leads"] for row in rows) == [10, 10]

    def test_a_duplicate_of_the_same_person_only_adds_the_held_call(self, connected, intern):
        """As when two leads are merged in Zoho, and the newer one goes on."""
        connected.add("1", "Asha", company="Acme")
        sync()
        connected.leads.clear()
        lead = connected.add("2", "Asha", company="Acme")
        sync()
        assert [lead.points for lead in ContentLead.objects.all()] == [10]
        lead["Discovery_call"] = "Held"
        sync()
        assert [(lead.zoho_id, lead.points) for lead in ContentLead.objects.all()] == [("1", 50)]

    def test_a_corrected_company_counts(self, connected, intern):
        connected.add("1", "Asha", company="Acme")
        lead = connected.add("2", "Asha", company="Acme")
        sync()
        lead["Company"] = "Bluebird"
        sync()
        assert ContentLead.objects.count() == 2

    @pytest.mark.parametrize("company", ["", None, "-", "N/A", "Unknown", "Self-employed"])
    def test_leads_without_a_company_are_not_duplicates(self, connected, intern, company):
        for number in ("1", "2"):
            connected.add(number, "Asha")["Company"] = company
        sync()
        assert ContentLead.objects.count() == 2

    def test_projects_count_their_companies_apart(self, workspace, create_user, connected, intern):
        other = make_project(workspace, create_user, "OT")
        ContentLead.objects.create(project=other, zoho_id="1", company="Acme", stage="booked", points=10)
        connected.add("2", "Asha", company="Acme")
        sync()
        assert ContentLead.objects.count() == 2

    def test_the_person_can_be_a_zoho_user(self, connected, workspace, project):
        first, second = make_named(workspace, project, "Asha"), make_named(workspace, project, "Asha")
        connected.add("1", {"id": "9", "name": "Asha", "email": second.email.upper()})
        # Two people have this name, so nobody can say which one it is
        connected.add("2", {"id": "9", "name": "Asha"})
        sync()
        assert ContentLead.objects.get(zoho_id="1").user == second
        assert ContentLead.objects.get(zoho_id="2").user is None
        assert first != second

    def test_an_admin_says_who_an_unknown_person_is(self, session_client, project, connected, intern):
        for number in ("1", "2"):
            connected.add(number, "A. Sharma")
        sync()
        assert leaderboard(session_client, project)["rows"] == []
        unassigned = info(session_client, project)["unassigned_leads"]
        assert [lead["sourced_by"] for lead in unassigned] == ["A. Sharma"] * 2

        url = reviews_url(project, f"leads/{unassigned[0]['id']}/")
        assert client_for(intern).patch(url, {"user_id": str(intern.id)}, format="json").status_code == 403
        response = session_client.patch(url, {"user_id": str(intern.id)}, format="json")

        assert response.data["zoho"]["unassigned_leads"] == []
        # The next ones are found without asking again
        connected.add("3", "A. Sharma")
        sync()
        assert leaderboard(session_client, project)["rows"][0]["total"] == 30

    def test_only_members_can_get_a_lead(self, session_client, workspace, project, connected):
        connected.add("1", "A. Sharma")
        sync()
        url = reviews_url(project, f"leads/{ContentLead.objects.get().id}/")
        response = session_client.patch(url, {"user_id": str(make_user(workspace).id)}, format="json")
        assert (response.status_code, response.data["code"]) == (400, "invalid_member")

    def test_many_leads_come_in_pages(self, connected, intern):
        connected.page_size = 2
        for number in range(5):
            connected.add(str(number), "Asha")
        sync()
        assert ContentLead.objects.count() == 5

    def test_later_looks_only_ask_for_changes(self, connected, intern):
        sync()
        assert "If-Modified-Since" not in connected.calls[-1]["headers"]
        sync()
        assert "If-Modified-Since" in connected.calls[-1]["headers"]

    def test_a_failure_is_shown_and_nothing_is_skipped(self, session_client, project, connected):
        connected.labels.remove("Sourced by")
        sync()
        data = info(session_client, project)
        assert "Sourced by" in data["last_error"]
        assert data["last_synced_at"] is None
        connected.labels.append("Sourced by")
        connected.failure = answer(400, {"error": "invalid_token"})
        sync()
        assert "does not accept" in info(session_client, project)["last_error"]
        connected.failure = None
        sync()
        assert info(session_client, project)["last_error"] == ""

    def test_zoho_that_does_not_answer(self, session_client, project, connected, monkeypatch):
        def fail(*args, **options):
            raise requests.ConnectionError("https://accounts.zoho.in/?client_secret=s3cret")

        monkeypatch.setattr("plane.content_review.zoho.requests.request", fail)
        sync()
        assert info(session_client, project)["last_error"] == "Zoho did not answer"

    def test_the_company_is_hidden_from_guests(self, session_client, workspace, project, connected, intern):
        connected.add("1", "Asha")
        sync()
        guest = client_for(make_user(workspace, project, role=5))
        [row] = leaderboard(guest, project)["rows"]
        assert (row["total"], row["leads"][0]["company"]) == (10, "")
        [row] = leaderboard(client_for(intern), project)["rows"]
        assert row["leads"][0]["company"] == "Company 1"

    def test_the_most_leads_win_a_tie(self, session_client, workspace, project, connected, intern):
        """Both have 20 points: one from a post with a high score, the other from two leads."""
        writer = make_named(workspace, project, "Bina")
        add_link(session_client, published(project, writer, score=10), linkedin(1))
        connected.add("1", "Asha")
        connected.add("2", "Asha")
        sync()
        rows = leaderboard(session_client, project)["rows"]
        assert [(str(row["user_id"]), row["rank"], row["total"]) for row in rows] == [
            (str(intern.id), 1, 20),
            (str(writer.id), 2, 20),
        ]
        assert rows[0]["average_score"] is None


@pytest.mark.contract
class TestDailyTurn:
    """The job runs every hour, at a quarter to the full hours in Nepal: 3:00 UTC is 8:45 there."""

    @staticmethod
    def reads(zoho, text):
        """Whether the job reads the leads at this time."""
        zoho.calls.clear()
        moment = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
        with patch("django.utils.timezone.now", lambda: moment):
            tasks.sync_all_zoho()
        return bool(zoho.calls)

    @pytest.mark.parametrize("hour,before,turn,after", [(9, "02", "03", "04"), (18, "11", "12", "13")])
    def test_once_a_day_before_the_chosen_hour(self, session_client, project, connected, hour, before, turn, after):
        assert save_settings(session_client, project, refresh_hour=hour).status_code == 200
        # The first leads are read as soon as Zoho is connected
        assert self.reads(connected, "2026-12-22T20:00:00")
        for day in ("2026-12-23", "2026-12-24"):
            hours = [text for text in (before, turn, after) if self.reads(connected, f"{day}T{text}:00:00")]
            assert hours == [turn]

    def test_a_turn_that_was_missed_or_failed_is_made_up_for(self, connected, monkeypatch):
        assert self.reads(connected, "2026-12-22T03:00:00")
        # The server was off at 3:00
        assert self.reads(connected, "2026-12-23T05:00:00")
        assert not self.reads(connected, "2026-12-23T06:00:00")
        with monkeypatch.context() as broken:
            broken.setattr("plane.content_review.zoho._read_leads", self.fail)
            self.reads(connected, "2026-12-24T03:00:00")
        assert ZohoConnection.objects.get().last_error == "Zoho did not answer"
        assert self.reads(connected, "2026-12-24T04:00:00")
        assert ZohoConnection.objects.get().last_error == ""

    @staticmethod
    def fail(connection):
        raise zoho_module.ZohoError("unavailable", "Zoho did not answer")
