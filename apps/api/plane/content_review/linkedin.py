# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""
A project's connections to LinkedIn: signing in, the pages, and the limit on calls per day. There is one connection for
each LinkedIn account, because the company's pages can belong to different accounts.
"""

# Python imports
from datetime import timedelta

# Django imports
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

# Module imports
from plane.license.utils.encryption import decrypt_data, encrypt_data

from .linkedin_client import SCOPES, LinkedInClient, LinkedInError, token_from_code, token_from_refresh
from .models import LinkedInConnection, LinkedInPage
from .services import ReviewError

# Admins are warned this long before someone has to connect LinkedIn again
WARN_BEFORE = timedelta(days=14)
_REFRESH_BEFORE = timedelta(days=7)


def encrypt(value):
    """`encrypt_data` returns an empty text when it fails, which must not pass for a stored secret."""
    encrypted = encrypt_data(value)
    if value and not encrypted:
        raise ReviewError("cannot_encrypt", "The secret could not be stored safely", 500)
    return encrypted


def get_connections(project_id):
    return LinkedInConnection.objects.filter(project_id=project_id).order_by("created_at")


def get_connection(project_id, connection_id):
    connection = get_connections(project_id).filter(pk=connection_id).first()
    if connection is None:
        raise ReviewError("not_found", "This LinkedIn account is not connected to the project any more", 404)
    return connection


def expires_at(connection):
    """When someone has to connect again, or None when it is not connected."""
    if not connection.access_token:
        return None
    return connection.refresh_expires_at if connection.refresh_token else connection.access_expires_at


def is_connected(connection):
    return bool(connection and connection.access_token and (expires_at(connection) or timezone.now()) > timezone.now())


def get_usable_pages(project_id):
    """The pages that the project uses, and that Plane can reach now."""
    connected = [connection.id for connection in get_connections(project_id) if is_connected(connection)]
    return LinkedInPage.objects.filter(connection_id__in=connected, is_active=True)


def has_connected(project_id):
    return any(is_connected(connection) for connection in get_connections(project_id))


def finds_posts(project_id):
    """Whether Plane looks for posts that people publish by hand."""
    return get_usable_pages(project_id).exists()


def add_connection(*, project_id, client_id, client_secret):
    """Prepare the sign-in of one more LinkedIn account. One that nobody signed in with yet is used again."""
    unused = [
        connection
        for connection in get_connections(project_id).filter(access_token="")
        if not LinkedInPage.objects.filter(connection=connection).exists()
    ]
    connection = unused[0] if unused else LinkedInConnection(project_id=project_id)
    return save_credentials(connection, client_id=client_id, client_secret=client_secret)


def save_credentials(connection, *, client_id, client_secret):
    """
    Store the keys of the company's LinkedIn app. Other keys end the connection that was made with the old ones. Several
    accounts can use the same app, so its secret has to be entered only once.
    """
    same_app = (
        get_connections(connection.project_id)
        .filter(client_id=client_id)
        .exclude(client_secret="")
        .exclude(pk=connection.pk)
    )
    if client_secret:
        connection.client_secret = encrypt(client_secret)
        same_app.update(client_secret=connection.client_secret)
    elif connection.client_id != client_id or not connection.client_secret:
        known = same_app.first()
        if known is None:
            raise ReviewError("secret_needed", "Enter the client secret of this app too", 400)
        connection.client_secret = known.client_secret
    if connection.client_id != client_id:
        _forget_tokens(connection)
    connection.client_id = client_id
    _save(connection)
    return connection


def _save(connection):
    # Not the number of calls: other processes count them in the database at the same time
    connection.save(
        update_fields=None
        if connection._state.adding
        else [
            "client_id",
            "client_secret",
            "access_token",
            "access_expires_at",
            "refresh_token",
            "refresh_expires_at",
            "connected_by",
            "last_error",
            "updated_at",
        ]
    )


def _forget_tokens(connection):
    connection.access_token = connection.refresh_token = ""
    connection.access_expires_at = connection.refresh_expires_at = None


def disconnect(connection):
    """Forget all secrets of the account. The pages that the project used, their posts and points stay."""
    _forget_tokens(connection)
    connection.client_secret = connection.last_error = ""
    _save(connection)
    if get_connections(connection.project_id).exclude(pk=connection.pk).exists():
        _drop_unused([connection])


def _drop_unused(connections):
    """Remove the accounts that are not connected and have no page that the project ever used."""
    for connection in connections:
        pages = LinkedInPage.objects.filter(connection=connection)
        if not is_connected(connection) and not pages.filter(tracked_since__isnull=False).exists():
            pages.delete()
            LinkedInConnection.objects.filter(pk=connection.pk).delete()


def _store_token(connection, token):
    connection.access_token = encrypt(token["access_token"])
    connection.access_expires_at = token["access_expires_at"] or timezone.now() + timedelta(days=60)
    if token["refresh_token"]:
        connection.refresh_token = encrypt(token["refresh_token"])
        connection.refresh_expires_at = token["refresh_expires_at"] or connection.refresh_expires_at


def connect(*, connection, code, redirect_uri, user):
    """
    Finish signing in, and store the pages that this person manages. The browser may still be signed in to LinkedIn with
    another account of the company, so nothing changes when it is not the right one.
    """
    token = token_from_code(connection.client_id, decrypt_data(connection.client_secret), redirect_uri, code)
    if not set(SCOPES.split()) <= token["scopes"] and token["scopes"] != {""}:
        raise LinkedInError("no_permission", "LinkedIn did not give Plane all the permissions it needs")
    client = LinkedInClient(token["access_token"], lambda: _count_call(connection))
    managed = client.get_page_ids()

    pages = LinkedInPage.objects.filter(project_id=connection.project_id)
    used = set(pages.filter(connection=connection, is_active=True).values_list("organization_id", flat=True))
    if used and not used & set(managed):
        raise LinkedInError("other_account", "This LinkedIn account does not manage the pages of the connected one")
    # A page stays with the account that already works for it
    others = [other for other in get_connections(connection.project_id) if other.pk != connection.pk]
    working = [other for other in others if is_connected(other)]
    taken = set(pages.filter(connection__in=working).values_list("organization_id", flat=True))
    names = {page_id: client.get_page_name(page_id) for page_id in managed if page_id not in taken}
    if managed and not names:
        raise LinkedInError("same_account", "All pages of this LinkedIn account are connected already")

    with transaction.atomic():
        _forget_tokens(connection)
        _store_token(connection, token)
        connection.connected_by = user
        connection.last_error = ""
        _save(connection)
        # Pages of an account that was tried before, and that nobody chose
        pages.filter(connection=connection, tracked_since__isnull=True).exclude(organization_id__in=names).delete()
        for page_id, name in names.items():
            LinkedInPage.objects.update_or_create(
                project_id=connection.project_id,
                organization_id=page_id,
                defaults={"connection": connection, "name": name[:255]},
            )
        # Accounts whose pages went to this one. A new account that nobody signed in with yet is still needed.
        _drop_unused([other for other in others if other.access_token or other.connected_by_id])


def choose_pages(connection, page_ids):
    """Set which pages of the account the project uses. Their posts are tracked from the first time on."""
    pages = {page.id: page for page in LinkedInPage.objects.filter(connection=connection)}
    if not set(page_ids) <= set(pages):
        raise ReviewError("invalid_page", "One of the pages is not connected", 400)
    for page in pages.values():
        page.is_active = page.id in page_ids
        if page.is_active and page.tracked_since is None:
            page.tracked_since = timezone.now()
        page.save(update_fields=["is_active", "tracked_since", "updated_at"])


def calls_left(connection):
    connection.refresh_from_db(fields=["calls_on", "calls_made"])
    made = connection.calls_made if connection.calls_on == timezone.now().date() else 0
    return max(settings.LINKEDIN_DAILY_CALLS - made, 0)


def _count_call(connection):
    """Note a call before it is made, and refuse it when LinkedIn's limit for the day is reached."""
    today = timezone.now().date()
    rows = LinkedInConnection.objects.filter(pk=connection.pk)
    rows.exclude(calls_on=today).update(calls_on=today, calls_made=0)
    # LinkedIn starts a new day at midnight UTC, and so does the server
    if not rows.filter(calls_made__lt=settings.LINKEDIN_DAILY_CALLS).update(calls_made=F("calls_made") + 1):
        raise LinkedInError("daily_limit", "Plane has used all the calls LinkedIn allows today")


def get_client(connection):
    """A client with a token that works. Renews the token when it is about to expire and LinkedIn allows that."""
    now = timezone.now()
    if not is_connected(connection):
        raise LinkedInError("reconnect", "The connection to LinkedIn has expired")
    if connection.refresh_token and connection.access_expires_at < now + _REFRESH_BEFORE:
        try:
            token = token_from_refresh(
                connection.client_id, decrypt_data(connection.client_secret), decrypt_data(connection.refresh_token)
            )
        except LinkedInError:
            # The old token may still work for some days
            if connection.access_expires_at <= now:
                raise
        else:
            _store_token(connection, token)
            _save(connection)
    access_token = decrypt_data(connection.access_token)
    if not access_token:
        raise LinkedInError("reconnect", "The connection to LinkedIn could not be read. Connect it again.")
    return LinkedInClient(access_token, lambda: _count_call(connection))
