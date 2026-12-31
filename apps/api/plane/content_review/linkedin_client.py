# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The calls to LinkedIn's API, https://learn.microsoft.com/linkedin/marketing. Nothing here knows about Plane."""

# Python imports
import re
import time
from datetime import timedelta
from urllib.parse import quote, urlencode

# Django imports
from django.conf import settings
from django.utils import timezone

# Third party imports
import requests

# Read the pages someone manages and the numbers of their posts, read posts, and publish posts
SCOPES = "rw_organization_admin r_organization_social w_organization_social"
_TIMEOUT = (10, 60)
# How long LinkedIn may take to process a file, as pauses in seconds that grow, so that waiting costs few calls
_PROCESSING_PAUSES = (3, 5, 10, 20, 40, 60, 90, 120, 180, 240, 300)


class LinkedInError(Exception):
    """
    A call that failed. `may_have_worked` is True when LinkedIn gave no clear answer, so what was asked for may
    have happened anyway.
    """

    def __init__(self, code, message, may_have_worked=False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.may_have_worked = may_have_worked


def _error_from(response):
    try:
        body = response.json()
        message = str(body.get("message") or body.get("error_description") or body.get("error") or "")
    except (ValueError, AttributeError):
        message = ""
    codes = {401: "reconnect", 403: "no_permission", 426: "old_version", 429: "too_many_calls"}
    return LinkedInError(
        codes.get(response.status_code, "refused" if response.status_code < 500 else "unavailable"),
        message[:1000] or f"LinkedIn answered with status {response.status_code}",
        may_have_worked=response.status_code >= 500,
    )


def _send(method, url, **options):
    """One request. Raises LinkedInError for everything but a success."""
    try:
        response = requests.request(method, url, timeout=_TIMEOUT, allow_redirects=False, **options)
    except requests.RequestException as error:
        # The error can contain the address with its secrets, so it is not repeated
        raise LinkedInError("unavailable", "LinkedIn did not answer", may_have_worked=True) from error
    if not response.ok or response.is_redirect:
        raise _error_from(response)
    return response


def _json(response):
    try:
        return response.json()
    except ValueError as error:
        raise LinkedInError("unavailable", "LinkedIn's answer could not be read", may_have_worked=True) from error


# Signing in


def authorization_url(client_id, redirect_uri, state):
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "scope": SCOPES,
        }
    )
    return f"{settings.LINKEDIN_AUTH_URL}/oauth/v2/authorization?{query}"


def _fetch_token(**values):
    answer = _json(_send("POST", f"{settings.LINKEDIN_AUTH_URL}/oauth/v2/accessToken", data=values))
    now = timezone.now()

    def moment(seconds):
        return now + timedelta(seconds=int(seconds)) if seconds else None

    if not answer.get("access_token"):
        raise LinkedInError("refused", "LinkedIn did not send an access token")
    return {
        "access_token": answer["access_token"],
        "access_expires_at": moment(answer.get("expires_in")),
        # Only for apps that LinkedIn approved for it
        "refresh_token": answer.get("refresh_token") or "",
        "refresh_expires_at": moment(answer.get("refresh_token_expires_in")),
        "scopes": set(re.split(r"[ ,]+", answer.get("scope") or "")),
    }


def token_from_code(client_id, client_secret, redirect_uri, code):
    return _fetch_token(
        grant_type="authorization_code",
        code=code,
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
    )


def token_from_refresh(client_id, client_secret, refresh_token):
    return _fetch_token(
        grant_type="refresh_token", refresh_token=refresh_token, client_id=client_id, client_secret=client_secret
    )


# Text

_RESERVED = re.compile(r"[|{}@\[\]()<>#\\*_~]")
_HASHTAG_OR_MENTION = re.compile(r"\{hashtag\|(?:\\#|#|＃)\|((?:\\.|[^}\\])*)\}|@\[((?:\\.|[^\]\\])*)\]\([^)]*\)")
_HASHTAG = re.compile(r"(?<!\w)#\w+")


def to_commentary(text):
    """Plain text in the notation of LinkedIn's posts, where some characters mean something unless escaped."""

    def escape(plain):
        return _RESERVED.sub(r"\\\g<0>", plain)

    parts, position = [], 0
    for hashtag in _HASHTAG.finditer(text):
        word = hashtag[0][1:]
        parts.append(escape(text[position : hashtag.start()]))
        # The long notation is only needed for a word with an underscore in it
        parts.append(f"{{hashtag|\\#|{escape(word)}}}" if "_" in word else hashtag[0])
        position = hashtag.end()
    parts.append(escape(text[position:]))
    return "".join(parts)


def from_commentary(commentary):
    """The text as people see it."""
    text = _HASHTAG_OR_MENTION.sub(
        lambda match: f"#{match[1]}" if match[1] is not None else match[2] or "", commentary or ""
    )
    return re.sub(r"\\([|{}@\[\]()<>#\\*_~])", r"\1", text)


class LinkedInClient:
    """Calls in the name of the connected person. `count_call` runs before each one and may refuse it."""

    def __init__(self, access_token, count_call):
        self.access_token = access_token
        self.count_call = count_call

    def _call(self, method, path, body=None, headers=None):
        self.count_call()
        return _send(
            method,
            f"{settings.LINKEDIN_API_URL}/rest/{path}",
            json=body,
            headers={
                "Authorization": f"Bearer {self.access_token}",
                "Linkedin-Version": settings.LINKEDIN_API_VERSION,
                "X-Restli-Protocol-Version": "2.0.0",
                **(headers or {}),
            },
        )

    # Pages

    def get_page_ids(self):
        """The ids of the pages the person is an admin of."""
        ids, start, count = [], 0, 100
        while True:
            answer = _json(
                self._call(
                    "GET",
                    f"organizationAcls?q=roleAssignee&role=ADMINISTRATOR&state=APPROVED&count={count}&start={start}",
                )
            )
            found = answer.get("elements") or []
            for element in found:
                urn = element.get("organization") or element.get("organizationTarget") or ""
                if urn.startswith("urn:li:organization:"):
                    ids.append(urn.rsplit(":", 1)[1])
            start += count
            if len(found) < count:
                return list(dict.fromkeys(ids))

    def get_page_name(self, page_id):
        return _json(self._call("GET", f"organizations/{page_id}")).get("localizedName") or page_id

    # Posts

    def get_posts(self, page_id):
        """The 100 newest posts of a page: their urn, text, and moment of publishing in milliseconds."""
        author = quote(f"urn:li:organization:{page_id}", safe="")
        answer = _json(
            self._call(
                "GET",
                f"posts?author={author}&q=author&count=100&sortBy=CREATED",
                headers={"X-RestLi-Method": "FINDER"},
            )
        )
        return [
            {
                "urn": post["id"],
                "text": from_commentary(post.get("commentary")),
                "published_at": post.get("publishedAt") or post.get("createdAt"),
            }
            for post in answer.get("elements") or []
            if post.get("lifecycleState", "PUBLISHED") == "PUBLISHED"
            and (post.get("publishedAt") or post.get("createdAt"))
        ]

    def get_counts(self, page_id, urns):
        """
        The lifetime numbers of posts of one kind, either all shares or all ugcPosts. LinkedIn leaves out posts
        that nobody saw or reacted to.
        """
        page = quote(f"urn:li:organization:{page_id}", safe="")
        kind = "ugcPosts" if urns[0].startswith("urn:li:ugcPost:") else "shares"
        listed = ",".join(quote(urn, safe="") for urn in urns)
        answer = _json(
            self._call(
                "GET",
                "organizationalEntityShareStatistics?q=organizationalEntity"
                f"&organizationalEntity={page}&{kind}=List({listed})",
            )
        )
        counts = {}
        for element in answer.get("elements") or []:
            numbers = element.get("totalShareStatistics") or {}
            urn = element.get("ugcPost") or element.get("share")
            # LinkedIn documents that likes can be below 0
            counts[urn] = {
                "impressions": max(numbers.get("impressionCount") or 0, 0),
                "likes": max(numbers.get("likeCount") or 0, 0),
                "comments": max(numbers.get("commentCount") or 0, 0),
                "shares": max(numbers.get("shareCount") or 0, 0),
            }
        return counts

    def create_post(self, page_id, text, content):
        """Publish. Returns the urn of the post. This is the only call that makes anything public."""
        response = self._call(
            "POST",
            "posts",
            {
                "author": f"urn:li:organization:{page_id}",
                "commentary": to_commentary(text),
                "visibility": "PUBLIC",
                "distribution": {
                    "feedDistribution": "MAIN_FEED",
                    "targetEntities": [],
                    "thirdPartyDistributionChannels": [],
                },
                "lifecycleState": "PUBLISHED",
                "isReshareDisabledByAuthor": False,
                **({"content": content} if content else {}),
            },
        )
        urn = response.headers.get("x-restli-id", "")
        if not urn.startswith("urn:li:"):
            raise LinkedInError("unavailable", "LinkedIn did not say which post it created", may_have_worked=True)
        return urn

    # Files

    def _start_upload(self, kind, page_id, **request):
        answer = _json(
            self._call(
                "POST",
                f"{kind}?action=initializeUpload",
                {"initializeUploadRequest": {"owner": f"urn:li:organization:{page_id}", **request}},
            )
        )
        return answer["value"]

    def upload_file(self, kind, page_id, size, parts):
        """
        Send an image or a document, whose content comes in `parts`, so that it is never in memory as a whole.
        Returns its urn at once: LinkedIn may still need a while to process it.
        """
        upload = self._start_upload(kind, page_id)
        _send(
            "PUT",
            upload["uploadUrl"],
            data=_Body(parts, size),
            headers={"Authorization": f"Bearer {self.access_token}", "Content-Type": "application/octet-stream"},
        )
        return upload[kind.removesuffix("s")]

    def upload_video(self, page_id, size, read):
        """Send a video in the parts LinkedIn asks for. `read(start, length)` returns its content."""
        upload = self._start_upload("videos", page_id, fileSizeBytes=size, uploadCaptions=False, uploadThumbnail=False)
        part_ids = []
        for part in upload["uploadInstructions"]:
            response = _send(
                "PUT",
                part["uploadUrl"],
                data=read(part["firstByte"], part["lastByte"] - part["firstByte"] + 1),
                headers={"Content-Type": "application/octet-stream"},
            )
            part_ids.append(response.headers.get("ETag", "").strip('"'))
        self._call(
            "POST",
            "videos?action=finalizeUpload",
            {
                "finalizeUploadRequest": {
                    "video": upload["video"],
                    "uploadToken": upload.get("uploadToken", ""),
                    "uploadedPartIds": part_ids,
                }
            },
        )
        return upload["video"]

    def wait_until_ready(self, kind, urns, keep_alive):
        """Wait until LinkedIn has processed the files. `keep_alive` runs before every look at them."""
        for pause in _PROCESSING_PAUSES:
            time.sleep(pause)
            keep_alive()
            waiting = []
            for urn in urns:
                answer = _json(self._call("GET", f"{kind}/{quote(urn, safe='')}"))
                if answer.get("status") == "PROCESSING_FAILED":
                    reason = answer.get("processingFailureReason") or "LinkedIn could not process the file"
                    raise LinkedInError("file_refused", str(reason)[:1000])
                if answer.get("status") != "AVAILABLE":
                    waiting.append(urn)
            urns = waiting
            if not urns:
                return
        raise LinkedInError("file_refused", "LinkedIn took too long to process the file")


class _Body:
    """A request body of a known length that is read while it is sent."""

    def __init__(self, parts, size):
        self.parts = parts
        self.size = size

    def __len__(self):
        return self.size

    def __iter__(self):
        return iter(self.parts)
