# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""
The leads that count for the leaderboard, read from Zoho CRM once a day. Someone checks each lead in Zoho and ticks
"Verified for leaderboard" there, so Plane does not judge leads itself. Plane only reads, it never changes Zoho.
"""

# Python imports
import re
import unicodedata
from collections import defaultdict
from datetime import timedelta
from urllib.parse import urlsplit

# Django imports
from django.conf import settings
from django.db import transaction
from django.utils import timezone

# Third party imports
import requests

# Module imports
from plane.db.models import ProjectMember
from plane.license.utils.encryption import decrypt_data

from .linkedin import encrypt
from .linkedin_points import last_time
from .models import ContentLead, LeadStage, ZohoConnection
from .services import ReviewError
from .states import read_review_settings

# Where each Zoho region signs in, and the domain its API answers on
REGIONS = {
    "com": ("https://accounts.zoho.com", "zohoapis.com"),
    "eu": ("https://accounts.zoho.eu", "zohoapis.eu"),
    "in": ("https://accounts.zoho.in", "zohoapis.in"),
    "com.au": ("https://accounts.zoho.com.au", "zohoapis.com.au"),
    "jp": ("https://accounts.zoho.jp", "zohoapis.jp"),
    "ca": ("https://accounts.zohocloud.ca", "zohoapis.ca"),
    "sa": ("https://accounts.zoho.sa", "zohoapis.sa"),
    "com.cn": ("https://accounts.zoho.com.cn", "zohoapis.com.cn"),
}
# The names of the fields in Zoho, as people see them there
VERIFIED, SOURCED_BY, CALL = "Verified for leaderboard", "Sourced by", "Discovery call"
_TIMEOUT = (10, 60)
_PER_PAGE = 200
# Changes that Zoho was still saving at the last look are read again
_OVERLAP = timedelta(hours=1)
# The job runs a quarter of an hour before each full hour in Nepal. A bit more time, so that it is never just too early.
_READ_BEFORE = timedelta(minutes=20)
# Zoho wants a company for each lead, so this is what people type when there is none
_NO_COMPANY = {
    "na",
    "none",
    "nil",
    "null",
    "unknown",
    "notapplicable",
    "nocompany",
    "individual",
    "self",
    "selfemployed",
}


class ZohoError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _send(method, url, **options):
    try:
        response = requests.request(method, url, timeout=_TIMEOUT, allow_redirects=False, **options)
    except requests.RequestException as error:
        # The error can contain secrets, so it is not repeated
        raise ZohoError("unavailable", "Zoho did not answer") from error
    # Nothing found, or nothing changed since the last look
    if response.status_code in (204, 304):
        return {}
    try:
        answer = response.json()
    except ValueError as error:
        raise ZohoError("unavailable", "Zoho's answer could not be read") from error
    if not isinstance(answer, dict):
        raise ZohoError("unavailable", "Zoho's answer could not be read")
    # Zoho's sign-in also answers with status 200 when it refuses something
    if not response.ok or "error" in answer:
        code = str(answer.get("code") or answer.get("error") or response.status_code)
        if response.status_code == 401 or code in ("invalid_code", "invalid_client", "invalid_token"):
            raise ZohoError("reconnect", f"Zoho does not accept the connection any more ({code})")
        raise ZohoError("refused", str(answer.get("message") or code)[:500])
    return answer


def _sign_in(region, **values):
    accounts, api_domain = REGIONS[region]
    # In the body: a secret in the address would end up in logs
    answer = _send("POST", f"{settings.ZOHO_ACCOUNTS_URL or accounts}/oauth/v2/token", data=values)
    if not answer.get("access_token"):
        raise ZohoError("refused", "Zoho did not send an access token")
    api_url = str(answer.get("api_domain") or f"https://www.{api_domain}")
    if not settings.ZOHO_ACCOUNTS_URL:
        # The token goes there, so it has to be Zoho
        parts = urlsplit(api_url)
        if parts.scheme != "https" or not re.fullmatch(rf"(?:[a-z0-9-]+\.)*{re.escape(api_domain)}", parts.netloc):
            raise ZohoError("refused", "Zoho sent an unknown address")
    return answer, api_url


def get_connection(project_id):
    return ZohoConnection.objects.filter(project_id=project_id).first()


def connect(*, project_id, region, client_id, client_secret, code):
    """Turn the code that Zoho showed, which works for a few minutes, into a permanent connection."""
    try:
        answer, _ = _sign_in(
            region, grant_type="authorization_code", client_id=client_id, client_secret=client_secret, code=code
        )
    except ZohoError as error:
        raise ReviewError("zoho_refused", error.message, 400) from error
    if not answer.get("refresh_token"):
        raise ReviewError("zoho_refused", "Zoho did not allow a permanent connection", 400)
    connection = get_connection(project_id) or ZohoConnection(project_id=project_id)
    connection.region, connection.client_id = region, client_id
    connection.client_secret = encrypt(client_secret)
    connection.refresh_token = encrypt(answer["refresh_token"])
    # Read everything again
    connection.last_synced_at, connection.last_error = None, ""
    connection.save()
    return connection


def disconnect(project_id):
    """Forget the secrets. The leads and their points stay."""
    ZohoConnection.objects.filter(project_id=project_id).update(client_secret="", refresh_token="", last_error="")


def is_due(connection):
    """
    Whether today's leads were not read yet. That happens shortly before the project's leaderboard gets its new
    numbers, or later when it did not work then.
    """
    hour = read_review_settings(connection.project_id).refresh_hour
    due_at = last_time(hour, timezone.now() + _READ_BEFORE) - _READ_BEFORE
    return connection.last_synced_at is None or connection.last_synced_at < due_at


def sync(connection):
    """Read the leads that changed since the last time. What fails is kept for the project's admins."""
    # Before reading, so that nothing that changes in the meantime is missed the next time
    started_at = timezone.now()
    try:
        _save_leads(connection, _read_leads(connection))
    except ZohoError as error:
        ZohoConnection.objects.filter(pk=connection.pk).update(last_error=error.message)
    else:
        ZohoConnection.objects.filter(pk=connection.pk).update(last_error="", last_synced_at=started_at)


def _read_leads(connection):
    """All verified leads among the ones that changed, as (id, company, person, stage)."""
    refresh_token = decrypt_data(connection.refresh_token)
    if not refresh_token:
        raise ZohoError("reconnect", "Connect Zoho again")
    answer, api_url = _sign_in(
        connection.region,
        grant_type="refresh_token",
        client_id=connection.client_id,
        client_secret=decrypt_data(connection.client_secret),
        refresh_token=refresh_token,
    )
    headers = {"Authorization": f"Zoho-oauthtoken {answer['access_token']}"}
    names = _find_fields(api_url, headers)

    changed = {}
    if connection.last_synced_at:
        since = connection.last_synced_at - _OVERLAP
        changed["If-Modified-Since"] = since.isoformat(timespec="seconds")
    # Zoho leaves out leads that became customers unless it is asked for both
    query = {"fields": ",".join(["Company", *names.values()]), "per_page": _PER_PAGE, "converted": "both"}
    leads, page = [], {"page": 1}
    while True:
        answer = _send("GET", f"{api_url}/crm/v8/Leads", params={**query, **page}, headers={**headers, **changed})
        for lead in answer.get("data") or []:
            stage = _stage(lead.get(names[CALL]))
            if lead.get(names[VERIFIED]) is True and stage:
                leads.append((str(lead["id"]), lead.get("Company") or "", lead.get(names[SOURCED_BY]), stage))
        info = answer.get("info") or {}
        if not info.get("more_records"):
            return leads
        # After 2,000 leads Zoho only goes on with this token
        token = info.get("next_page_token")
        page = {"page_token": token} if token else {"page": info.get("page", page.get("page", 1)) + 1}


def _find_fields(api_url, headers):
    """Zoho's own names of the fields, which it makes up when someone adds a field."""
    answer = _send("GET", f"{api_url}/crm/v8/settings/fields", params={"module": "Leads"}, headers=headers)
    by_label = {}
    for field in answer.get("fields") or []:
        by_label[str(field.get("field_label") or "").strip().lower()] = field["api_name"]
    missing = [label for label in (VERIFIED, SOURCED_BY, CALL) if label.lower() not in by_label]
    if missing:
        raise ZohoError("missing_fields", f"Leads in Zoho have no field called: {', '.join(missing)}")
    return {label: by_label[label.lower()] for label in (VERIFIED, SOURCED_BY, CALL)}


def _stage(value):
    """A held call was booked before, so one field with the options Booked and Held is enough."""
    text = str(value or "").lower()
    if re.search(r"\bheld\b", text):
        return LeadStage.HELD
    return LeadStage.BOOKED if re.search(r"\bbooked\b", text) else None


def _person(value):
    """The name, and the address when Zoho has one. The field can be text, a choice, or a Zoho user."""
    if isinstance(value, dict):
        return str(value.get("name") or value.get("full_name") or "").strip(), str(value.get("email") or "").strip()
    text = str(value or "").strip()
    return text, text if "@" in text else ""


def _company_key(company):
    """The name without what differs when two people type it: capitals, spaces and punctuation. Empty without a name."""
    text = unicodedata.normalize("NFKC", company).casefold()
    key = "".join(character for character in text if unicodedata.category(character)[0] not in "PZC")
    return "" if key in _NO_COMPANY else key


def _raise_stage(lead, stage, points):
    """Points stay whatever happens in Zoho. A lead only ever goes up, when the booked call was held."""
    if lead.stage == LeadStage.BOOKED and stage == LeadStage.HELD:
        lead.stage, lead.points = stage, max(points[stage], lead.points)


def _save_leads(connection, leads):
    """
    Each company counts once, for the person of its oldest lead. A lead without a company has nothing to compare, so it
    counts.
    """
    project_id = connection.project_id
    points = dict(zip((LeadStage.BOOKED, LeadStage.HELD), read_review_settings(project_id).lead_points))
    find_member = _member_finder(project_id)
    with transaction.atomic():
        saved, by_company = {}, {}
        for lead in ContentLead.objects.select_for_update().filter(project_id=project_id).order_by("created_at"):
            saved[lead.zoho_id] = lead
            by_company.setdefault(_company_key(lead.company), lead)
        # Zoho's ids are numbers that grow, and the oldest lead of a company is the one that counts
        for zoho_id, company, person, stage in sorted(leads, key=lambda lead: (len(lead[0]), lead[0])):
            company = company[:255]
            key = _company_key(company)
            name, email = _person(person)
            user_id = find_member(name, email)
            lead = saved.get(zoho_id)
            if lead is None and key and key in by_company:
                # Someone can also merge two leads in Zoho, and then only the newer one goes on
                counted = by_company[key]
                if user_id and counted.user_id == user_id:
                    _raise_stage(counted, stage, points)
                    counted.save()
                continue
            if lead is None:
                lead = ContentLead(project_id=project_id, zoho_id=zoho_id, stage=stage, points=points[stage])
            lead.company = company or lead.company
            _raise_stage(lead, stage, points)
            if lead.user_id is None:
                lead.sourced_by, lead.user_id = (name or email)[:255], user_id
            lead.save()
            by_company.setdefault(key, lead)


def _member_finder(project_id):
    """
    Returns a function that finds the project member for a name or address from Zoho. Two people with the same name
    are nobody: then an admin has to say who it is. That choice also holds for the next leads with this name.
    """
    by_email, by_name = {}, defaultdict(set)
    for member in ProjectMember.objects.filter(
        project_id=project_id, is_active=True, member__is_bot=False
    ).select_related("member"):
        user = member.member
        by_email[(user.email or "").lower()] = user.id
        for name in (user.display_name, f"{user.first_name} {user.last_name}"):
            if name.strip():
                by_name[" ".join(name.lower().split())].add(user.id)
    chosen = {
        name.lower(): user_id
        for name, user_id in ContentLead.objects.filter(project_id=project_id, user__isnull=False)
        .exclude(sourced_by="")
        .order_by("updated_at")
        .values_list("sourced_by", "user_id")
    }

    def find(name, email):
        if email and email.lower() in by_email:
            return by_email[email.lower()]
        found = by_name.get(" ".join(name.lower().split()), set())
        return next(iter(found)) if len(found) == 1 else chosen.get((name or email).lower())

    return find


def assign_lead(*, project_id, lead_id, user_id):
    """Say who sourced a lead, for this one and for the others with the same name that belong to nobody yet."""
    if not ProjectMember.objects.filter(project_id=project_id, member_id=user_id, is_active=True).exists():
        raise ReviewError("invalid_member", "Choose a member of this project", 400)
    lead = ContentLead.objects.filter(project_id=project_id, pk=lead_id).first()
    if lead is None:
        raise ReviewError("not_found", "Lead not found", 404)
    lead.user_id = user_id
    lead.save(update_fields=["user", "updated_at"])
    if lead.sourced_by:
        ContentLead.objects.filter(project_id=project_id, user__isnull=True, sourced_by__iexact=lead.sourced_by).update(
            user_id=user_id
        )
