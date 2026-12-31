# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Endpoints of the LinkedIn post editor, publishing, and the connections to LinkedIn and Zoho."""

# Python imports
import secrets
from urllib.parse import urlencode

# Django imports
from django.core import signing
from django.db.models import Exists, OuterRef
from django.http import HttpResponseRedirect
from django.utils import timezone

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE, allow_permission, issue_hidden_from_guest
from plane.db.models import Issue, Project
from plane.settings.storage import S3Storage
from plane.utils.host import base_host

from . import linkedin, publishing, zoho
from .approvals import get_approval, get_draft, get_problem, is_changed_since
from .link_card import read_link
from .linkedin_client import LinkedInError, authorization_url
from .linkedin_sync import rank_posts
from .models import ContentLead, ContentPost, LinkedInPage, LinkedInPost
from .post_drafts import (
    describe_draft,
    describe_file,
    find_issue,
    finish_upload,
    get_file,
    get_lock,
    save_draft,
    start_upload,
)
from .posts import link_to
from .serializers import (
    AssignLeadSerializer,
    LinkedInKeysSerializer,
    LinkedInSettingsSerializer,
    PostDraftSerializer,
    PostLinkSerializer,
    PostUploadSerializer,
    PublishSerializer,
    ResolvePublicationSerializer,
    ZohoSettingsSerializer,
)
from .services import ReviewError, get_review_access
from .states import is_project_admin
from .tasks import sync_linkedin, sync_zoho
from .views import ContentReviewBaseEndpoint

_MAX_CHOICES = 20
_STATE_SALT, _STATE_MAX_AGE = "content-review-linkedin", 15 * 60


def read(serializer_class, data):
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def describe_page_post(post):
    return {
        "id": post.id,
        "text": post.text[:300],
        "link": link_to(post.urn),
        "page_name": post.page.name,
        "published_at": post.published_at,
    }


def describe_account(connection):
    """One LinkedIn account, for the project's admins. Its secrets never leave the server."""
    expires_at = linkedin.expires_at(connection)
    return {
        "id": connection.id,
        "client_id": connection.client_id,
        "has_secret": bool(connection.client_secret),
        "is_connected": linkedin.is_connected(connection),
        "expires_at": expires_at,
        "expires_soon": bool(expires_at and expires_at < timezone.now() + linkedin.WARN_BEFORE),
        "last_synced_at": connection.last_synced_at,
        "last_error": connection.last_error,
        "pages": list(LinkedInPage.objects.filter(connection=connection).values("id", "name", "is_active")),
    }


class PostBaseEndpoint(ContentReviewBaseEndpoint):
    @staticmethod
    def require_visible(request, slug, project_id, issue_id):
        if issue_hidden_from_guest(request, slug, project_id, issue_id):
            raise ReviewError("not_allowed", "You cannot see this work item", 403)

    @staticmethod
    def require_publisher(request, project_id):
        if not get_review_access(request.user, project_id).can_view:
            raise ReviewError("not_allowed", "Only reviewers and project admins can publish", 403)

    @staticmethod
    def describe(request, slug, project_id, issue_id):
        """The post, whether it is approved, and how far publishing is."""
        issue = find_issue(slug, project_id, issue_id)
        publishing.settle_stuck(issue.linkedin_publications.all())
        draft, approval = get_draft(issue.id), get_approval(issue.id)
        can_publish = get_review_access(request.user, project_id).can_view
        publication = publishing.get_current(issue.id)
        return Response(
            {
                **describe_draft(draft),
                "lock": get_lock(issue),
                "problem": get_problem(draft) if draft and draft.version else None,
                "is_approved": approval is not None,
                "is_changed_since_approval": is_changed_since(draft, approval),
                "can_publish": can_publish,
                "publish_problem": publishing.get_publish_problem(issue, draft) if can_publish else None,
                "pages": list(linkedin.get_usable_pages(project_id).values("id", "name") if can_publish else []),
                "publication": publication
                and {
                    "status": publication.status,
                    "error_code": publication.error_code,
                    "error_message": publication.error_message,
                    "page_name": publication.page.name,
                    "link": link_to(publication.urn) if publication.urn else "",
                    "is_finished": publication.finished_at is not None,
                },
            },
            status=status.HTTP_200_OK,
        )


class PostDraftEndpoint(PostBaseEndpoint):
    """The LinkedIn post of a work item. Whoever may change the work item may write it."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def get(self, request, slug, project_id, pk):
        self.require_visible(request, slug, project_id, pk)
        return self.describe(request, slug, project_id, pk)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER], creator=True, model=Issue)
    def put(self, request, slug, project_id, pk):
        values = read(PostDraftSerializer, request.data)
        base_version = values.pop("base_version")
        save_draft(slug=slug, project_id=project_id, issue_id=pk, values=values, base_version=base_version)
        return self.describe(request, slug, project_id, pk)


class PostLinkEndpoint(PostBaseEndpoint):
    @allow_permission([ROLE.ADMIN, ROLE.MEMBER], creator=True, model=Issue)
    def post(self, request, slug, project_id, pk):
        """Read the card of a web page. Nothing is saved but its picture."""
        url = read(PostLinkSerializer, request.data)["url"]
        card = read_link(issue=find_issue(slug, project_id, pk), url=url, user=request.user)
        return Response({**card, "file": card["file"] and describe_file(card["file"])}, status=status.HTTP_200_OK)


class PostFilesEndpoint(PostBaseEndpoint):
    @allow_permission([ROLE.ADMIN, ROLE.MEMBER], creator=True, model=Issue)
    def post(self, request, slug, project_id, pk):
        """Where the browser can upload a file to."""
        values = read(PostUploadSerializer, request.data)
        asset, upload = start_upload(
            request=request,
            slug=slug,
            project_id=project_id,
            issue_id=pk,
            kind=values["attachment"],
            name=values["name"],
            file_type=values["type"],
            size=values["size"],
        )
        return Response({"asset_id": str(asset.id), "upload_data": upload}, status=status.HTTP_201_CREATED)


class PostFileEndpoint(PostBaseEndpoint):
    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def get(self, request, slug, project_id, pk, asset_id):
        """Show or download the file. `?download=1` keeps its name."""
        self.require_visible(request, slug, project_id, pk)
        find_issue(slug, project_id, pk)
        asset = get_file(pk, asset_id)
        url = S3Storage(request=request).generate_presigned_url(
            object_name=asset.asset.name,
            disposition="attachment" if request.GET.get("download") else "inline",
            filename=asset.attributes.get("name"),
            content_type=asset.attributes.get("type"),
        )
        return HttpResponseRedirect(url)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER], creator=True, model=Issue)
    def patch(self, request, slug, project_id, pk, asset_id):
        """The upload is done: check whether LinkedIn would take the file."""
        find_issue(slug, project_id, pk)
        return Response(describe_file(finish_upload(get_file(pk, asset_id))), status=status.HTTP_200_OK)


class PublishEndpoint(PostBaseEndpoint):
    """Reviewers and project admins can publish an approved post on one of the project's pages."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, pk):
        self.require_publisher(request, project_id)
        values = read(PublishSerializer, request.data)
        publishing.start(
            slug=slug,
            project_id=project_id,
            issue_id=pk,
            page_id=values["page_id"],
            post_version=values["version"],
            user=request.user,
        )
        return self.describe(request, slug, project_id, pk)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def patch(self, request, slug, project_id, pk):
        """LinkedIn did not answer, so someone looked whether the post is on the page."""
        self.require_publisher(request, project_id)
        publishing.resolve(
            slug=slug,
            project_id=project_id,
            issue_id=pk,
            is_on_page=read(ResolvePublicationSerializer, request.data)["is_on_page"],
            user=request.user,
            origin=base_host(request=request, is_app=True),
        )
        return self.describe(request, slug, project_id, pk)


class PostChoicesEndpoint(PostBaseEndpoint):
    @allow_permission([ROLE.ADMIN, ROLE.MEMBER], creator=True, model=Issue)
    def get(self, request, slug, project_id, pk):
        """The posts on the pages that could be the one of this work item, the most similar ones first."""
        issue = find_issue(slug, project_id, pk)
        approval = get_approval(issue.id)
        ranked = rank_posts(project_id, [issue], {issue.id: approval})[issue.id] if approval else []
        return Response(
            [describe_page_post(post) for _, post in ranked[:_MAX_CHOICES]],
            status=status.HTTP_200_OK,
        )


# Connections


def _redirect_uri(request):
    """LinkedIn only accepts an address that was entered in the app before, so it is the same for all projects."""
    return f"{base_host(request=request).rstrip('/')}/api/content-reviews/linkedin/callback/"


class ConnectionsEndpoint(ContentReviewBaseEndpoint):
    """The connections to LinkedIn and Zoho, and what they need an admin for."""

    @allow_permission([ROLE.ADMIN])
    def get(self, request, slug, project_id):
        return self.describe(request, project_id)

    @staticmethod
    def describe(request, project_id):
        zoho_connection = zoho.get_connection(project_id)
        # Not `content_posts__isnull`, which also sees the ones that were removed
        posts = (
            LinkedInPost.objects.filter(project_id=project_id, page__is_active=True)
            .filter(~Exists(ContentPost.objects.filter(page_post=OuterRef("pk"))))
            .select_related("page")
        )
        leads = ContentLead.objects.filter(project_id=project_id, user__isnull=True)
        return Response(
            {
                "linkedin": {
                    "redirect_uri": _redirect_uri(request),
                    "accounts": [describe_account(connection) for connection in linkedin.get_connections(project_id)],
                    "unconnected_posts": [describe_page_post(post) for post in posts[:_MAX_CHOICES]],
                },
                "zoho": {
                    "region": zoho_connection.region if zoho_connection else "",
                    "client_id": zoho_connection.client_id if zoho_connection else "",
                    "is_connected": bool(zoho_connection and zoho_connection.refresh_token),
                    "last_synced_at": zoho_connection and zoho_connection.last_synced_at,
                    "last_error": zoho_connection.last_error if zoho_connection else "",
                    "unassigned_leads": list(leads.values("id", "company", "sourced_by", "stage")[:100]),
                },
            },
            status=status.HTTP_200_OK,
        )


class LinkedInAccountsEndpoint(ConnectionsEndpoint):
    http_method_names = ["post", "options"]

    @allow_permission([ROLE.ADMIN])
    def post(self, request, slug, project_id):
        """Add a LinkedIn account. Someone still has to sign in with it."""
        values = read(LinkedInKeysSerializer, request.data)
        linkedin.add_connection(
            project_id=project_id, client_id=values["client_id"], client_secret=values["client_secret"]
        )
        return self.describe(request, project_id)


class LinkedInAccountEndpoint(ConnectionsEndpoint):
    http_method_names = ["put", "delete", "options"]

    @allow_permission([ROLE.ADMIN])
    def put(self, request, slug, project_id, connection_id):
        """Store the keys of the LinkedIn app, or choose the pages."""
        values = read(LinkedInSettingsSerializer, request.data)
        connection = linkedin.get_connection(project_id, connection_id)
        if "client_id" in values:
            linkedin.save_credentials(connection, client_id=values["client_id"], client_secret=values["client_secret"])
        if "active_page_ids" in values:
            linkedin.choose_pages(connection, set(values["active_page_ids"]))
            sync_linkedin.delay(str(project_id))
        return self.describe(request, project_id)

    @allow_permission([ROLE.ADMIN])
    def delete(self, request, slug, project_id, connection_id):
        linkedin.disconnect(linkedin.get_connection(project_id, connection_id))
        return self.describe(request, project_id)


class LinkedInSignInEndpoint(ContentReviewBaseEndpoint):
    @allow_permission([ROLE.ADMIN])
    def post(self, request, slug, project_id, connection_id):
        """The address on LinkedIn where a page admin allows Plane to use the pages."""
        connection = linkedin.get_connection(project_id, connection_id)
        if not connection.client_id or not connection.client_secret:
            raise ReviewError("no_credentials", "Save the client ID and the client secret first", 409)
        # Only the browser that started can finish, so nobody can be made to connect the account of someone else
        nonce = secrets.token_urlsafe(16)
        request.session["linkedin_sign_in"] = nonce
        state = signing.dumps(
            {
                "project": str(project_id),
                "connection": str(connection.id),
                "user": str(request.user.id),
                "nonce": nonce,
            },
            salt=_STATE_SALT,
        )
        return Response(
            {"url": authorization_url(connection.client_id, _redirect_uri(request), state)}, status=status.HTTP_200_OK
        )


class LinkedInCallbackEndpoint(ContentReviewBaseEndpoint):
    """LinkedIn sends the browser here with a code, whether or not the person allowed it."""

    def get(self, request):
        try:
            state = signing.loads(request.GET.get("state", ""), salt=_STATE_SALT, max_age=_STATE_MAX_AGE)
        except signing.BadSignature as error:
            raise ReviewError("sign_in_expired", "Start again: this sign-in is no longer valid", 400) from error
        nonce = request.session.pop("linkedin_sign_in", "")
        if state["user"] != str(request.user.id) or not secrets.compare_digest(state["nonce"], nonce):
            raise ReviewError("sign_in_expired", "Start again: this sign-in was started by someone else", 400)
        project = Project.objects.filter(pk=state["project"]).select_related("workspace").first()
        if project is None or not is_project_admin(request.user, project.id):
            raise ReviewError("not_allowed", "Only project admins can connect LinkedIn", 403)
        result = self._connect(request, project, state["connection"])
        query = urlencode({"tab": "settings", "linkedin": result})
        origin = base_host(request=request, is_app=True).rstrip("/")
        return HttpResponseRedirect(f"{origin}/{project.workspace.slug}/projects/{project.id}/review?{query}")

    @staticmethod
    def _connect(request, project, connection_id):
        """The word for the settings page to show a message for."""
        if request.GET.get("error") or not request.GET.get("code"):
            return "cancelled"
        connection = linkedin.get_connection(project.id, connection_id)
        try:
            linkedin.connect(
                connection=connection,
                code=request.GET["code"],
                redirect_uri=_redirect_uri(request),
                user=request.user,
            )
        except LinkedInError as error:
            return error.code
        sync_linkedin.delay(str(project.id))
        return "connected"


class LinkedInSyncEndpoint(ConnectionsEndpoint):
    """Look for new posts, numbers and leads now, instead of waiting for the next time."""

    http_method_names = ["post", "options"]

    @allow_permission([ROLE.ADMIN])
    def post(self, request, slug, project_id):
        zoho_connection = zoho.get_connection(project_id)
        if linkedin.has_connected(project_id):
            sync_linkedin.delay(str(project_id))
        if zoho_connection and zoho_connection.refresh_token:
            sync_zoho.delay(str(zoho_connection.id))
        return Response(status=status.HTTP_204_NO_CONTENT)


class ZohoConnectionEndpoint(ConnectionsEndpoint):
    http_method_names = ["put", "delete", "options"]

    @allow_permission([ROLE.ADMIN])
    def put(self, request, slug, project_id):
        connection = zoho.connect(project_id=project_id, **read(ZohoSettingsSerializer, request.data))
        sync_zoho.delay(str(connection.id))
        return self.describe(request, project_id)

    @allow_permission([ROLE.ADMIN])
    def delete(self, request, slug, project_id):
        zoho.disconnect(project_id)
        return self.describe(request, project_id)


class ContentLeadEndpoint(ConnectionsEndpoint):
    http_method_names = ["patch", "options"]

    @allow_permission([ROLE.ADMIN])
    def patch(self, request, slug, project_id, lead_id):
        """Say who sourced a lead that Plane could not match to a member."""
        user_id = read(AssignLeadSerializer, request.data)["user_id"]
        zoho.assign_lead(project_id=project_id, lead_id=lead_id, user_id=user_id)
        return self.describe(request, project_id)
