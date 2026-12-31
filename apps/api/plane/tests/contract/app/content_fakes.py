# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Stand-ins for LinkedIn, Zoho and the file storage. No test may ever reach the real ones."""

import hashlib
import io
import json
import re
import struct
import zlib
from itertools import count
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
import requests
from botocore.exceptions import ClientError

LINKEDIN_IDS = count(7_400_000_000_000_000_001)


def answer(status=200, body=None, headers=None):
    response = requests.Response()
    response.status_code = status
    response._content = b"" if body is None else json.dumps(body).encode()
    response.headers.update(headers or {})
    return response


class FakeStorage:
    """An S3 bucket in memory."""

    aws_storage_bucket_name = "uploads"

    def __init__(self):
        self.files = {}
        self.reads = 0

    def __call__(self, request=None):
        return self

    @property
    def s3_client(self):
        return self

    def put(self, key, content):
        self.files[key] = content

    def etag(self, key):
        return f'"{hashlib.md5(self.files[key]).hexdigest()}"'

    def head_object(self, Bucket, Key):
        if Key not in self.files:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {"ContentLength": len(self.files[Key]), "ETag": self.etag(Key)}

    def get_object(self, Bucket, Key, Range, IfMatch):
        self.reads += 1
        if self.etag(Key).strip('"') != IfMatch:
            raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "GetObject")
        start, end = re.fullmatch(r"bytes=(\d+)-(\d+)", Range).groups()
        return {"Body": io.BytesIO(self.files[Key][int(start) : int(end) + 1])}

    def generate_presigned_post(self, object_name, file_type, file_size):
        return {"url": "https://storage.test/uploads", "fields": {"key": object_name}}

    def generate_presigned_url(self, object_name, disposition, filename, content_type):
        return f"https://storage.test/{object_name}?{disposition}"

    def upload_file(self, file_obj, object_name, extra_args):
        self.put(object_name, file_obj.read())
        return True

    def delete_files(self, object_names):
        for name in object_names:
            self.files.pop(name, None)
        return True


class FakeLinkedIn:
    """LinkedIn's API, as far as Plane uses it. `fail` makes the next call to an address go wrong."""

    def __init__(self):
        self.pages = {"111": "CloudPro AI", "222": "D2I"}
        # The account that signs in, and the pages that each account manages
        self.token = "access-1"
        self.managed = {"access-1": ["111", "222"]}
        self.posts = []
        self.counts = {}
        self.uploads = {}
        self.calls = []
        self.failures = []
        self.scope = "r_organization_social,rw_organization_admin,w_organization_social"
        self.refresh_token = ""

    def sign_in_as(self, token, *pages):
        """From now on, another account is signed in to LinkedIn in the browser."""
        self.token = token
        self.managed[token] = list(pages)

    def fail(self, part, result, times=1):
        self.failures.append([part, result, times])

    def add_post(self, text, published_at, page_id="111", kind="share", **counts):
        urn = f"urn:li:{kind}:{next(LINKEDIN_IDS)}"
        self.posts.insert(0, {"page": page_id, "urn": urn, "text": text, "at": int(published_at.timestamp() * 1000)})
        if counts:
            self.count(urn, **counts)
        return urn

    def count(self, urn, impressions=0, likes=0, comments=0, shares=0):
        self.counts[urn] = {
            "impressionCount": impressions,
            "likeCount": likes,
            "commentCount": comments,
            "shareCount": shares,
        }

    def made(self, method, part):
        return [call for call in self.calls if call["method"] == method and part in call["url"]]

    def request(self, method, url, timeout=None, allow_redirects=None, headers=None, json=None, data=None, **options):
        parts = urlsplit(url)
        if data is not None and not isinstance(data, (dict, bytes)):
            data = b"".join(data)
        self.calls.append({"method": method, "url": url, "headers": headers or {}, "json": json, "data": data})
        for failure in self.failures:
            if failure[0] in f"{method} {url}" and failure[2]:
                failure[2] -= 1
                if isinstance(failure[1], Exception):
                    raise failure[1]
                return failure[1]
        if parts.path == "/oauth/v2/accessToken":
            body = {"access_token": self.token, "expires_in": 5_184_000, "scope": self.scope}
            if self.refresh_token:
                body |= {"refresh_token": self.refresh_token, "refresh_token_expires_in": 31_536_000}
            return answer(body=body)
        if parts.path.startswith("/upload/"):
            self.uploads[parts.path] = data
            return answer(201, headers={"ETag": f'"{parts.path}"'})
        managed = self.managed[headers["Authorization"].removeprefix("Bearer ")]
        assert headers["Linkedin-Version"] and headers["X-Restli-Protocol-Version"] == "2.0.0"
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        owner = (json or {}).get("author") or (json or {}).get("initializeUploadRequest", {}).get("owner")
        page = owner or query.get("author") or query.get("organizationalEntity")
        if page and page.rsplit(":", 1)[1] not in managed:
            return answer(403, {"message": "This account does not manage the page"})
        return self._rest(method, parts, json, managed)

    def _rest(self, method, parts, body, managed):
        path, query = parts.path.removeprefix("/rest/"), {k: v[0] for k, v in parse_qs(parts.query).items()}
        if path == "organizationAcls":
            return answer(body={"elements": [{"organization": f"urn:li:organization:{pk}"} for pk in managed]})
        if path.startswith("organizations/"):
            return answer(body={"localizedName": self.pages[path.split("/")[1]]})
        if path == "posts" and method == "GET":
            page = query["author"].rsplit(":", 1)[1]
            return answer(
                body={
                    "elements": [
                        {
                            "id": post["urn"],
                            "commentary": post["text"],
                            "publishedAt": post["at"],
                            "lifecycleState": "PUBLISHED",
                        }
                        for post in self.posts
                        if post["page"] == page
                    ]
                }
            )
        if path == "organizationalEntityShareStatistics":
            kind = "ugcPosts" if "ugcPosts" in query else "shares"
            urns = [unquote(urn) for urn in query[kind].removeprefix("List(").removesuffix(")").split(",")]
            return answer(
                body={
                    "elements": [
                        {kind.removesuffix("s"): urn, "totalShareStatistics": self.counts[urn]}
                        for urn in urns
                        if urn in self.counts
                    ]
                }
            )
        if query.get("action") == "initializeUpload":
            number = next(LINKEDIN_IDS)
            kind = path.removesuffix("s")
            value = {kind: f"urn:li:{kind}:{number}", "uploadUrl": f"https://www.linkedin.com/upload/{number}"}
            if kind == "video":
                size, part = body["initializeUploadRequest"]["fileSizeBytes"], 4 * 1024 * 1024
                value["uploadToken"] = "token"
                value["uploadInstructions"] = [
                    {
                        "uploadUrl": f"https://www.linkedin.com/upload/{number}/{start}",
                        "firstByte": start,
                        "lastByte": min(start + part, size) - 1,
                    }
                    for start in range(0, size, part)
                ]
            return answer(body={"value": value})
        if query.get("action") == "finalizeUpload":
            return answer()
        if path.split("/")[0] in ("images", "videos", "documents"):
            return answer(body={"status": "AVAILABLE"})
        if path == "posts" and method == "POST":
            urn = f"urn:li:share:{next(LINKEDIN_IDS)}"
            return answer(201, headers={"x-restli-id": urn})
        raise AssertionError(f"Unexpected call: {method} {parts.geturl()}")


class FakeZoho:
    """Zoho CRM with leads in memory."""

    def __init__(self):
        self.leads = []
        self.labels = ["Verified for leaderboard", "Sourced by", "Discovery call"]
        self.calls = []
        self.failure = None
        self.page_size = 200

    def add(self, zoho_id, sourced_by, call="Booked", verified=True, company=None):
        self.leads.append(
            {
                "id": zoho_id,
                "Company": f"Company {zoho_id}" if company is None else company,
                "Verified_for_leaderboard": verified,
                "Sourced_by": sourced_by,
                "Discovery_call": call,
            }
        )
        return self.leads[-1]

    def request(self, method, url, timeout=None, allow_redirects=None, headers=None, params=None, data=None):
        self.calls.append({"method": method, "url": url, "headers": headers or {}, "params": params, "data": data})
        path = urlsplit(url).path
        # A response with an error counts as False
        if self.failure is not None:
            return self.failure
        if path == "/oauth/v2/token":
            body = {"access_token": "zoho-1", "expires_in": 3600, "api_domain": "https://www.zohoapis.in"}
            if data["grant_type"] == "authorization_code":
                body["refresh_token"] = "zoho-refresh"
            return answer(body=body)
        assert headers["Authorization"] == "Zoho-oauthtoken zoho-1"
        if path == "/crm/v8/settings/fields":
            return answer(
                body={
                    "fields": [
                        {"field_label": label, "api_name": label.capitalize().replace(" ", "_")}
                        for label in self.labels
                    ]
                }
            )
        assert path == "/crm/v8/Leads" and params["converted"] == "both"
        start = int(params.get("page_token") or (params["page"] - 1) * self.page_size)
        found = self.leads[start : start + self.page_size]
        if not found:
            return answer(204)
        more = start + self.page_size < len(self.leads)
        info = {"more_records": more, "next_page_token": str(start + self.page_size) if more else None}
        return answer(body={"data": found, "info": info})


@pytest.fixture(autouse=True)
def no_network():
    """Whatever is not replaced by a stand-in fails instead of reaching the internet."""

    def refuse(self, method, url, *args, **kwargs):
        raise AssertionError(f"A test tried to reach {url}")

    with patch("requests.sessions.Session.request", refuse):
        yield


@pytest.fixture
def storage():
    fake = FakeStorage()
    with (
        patch("plane.content_review.post_files.S3Storage", fake),
        patch("plane.content_review.post_drafts.S3Storage", fake),
        patch("plane.content_review.post_views.S3Storage", fake),
        patch("plane.content_review.link_card.S3Storage", fake),
    ):
        yield fake


@pytest.fixture
def linkedin():
    fake = FakeLinkedIn()
    with (
        patch("plane.content_review.linkedin_client.requests.request", fake.request),
        patch("plane.content_review.linkedin_client.time.sleep"),
    ):
        yield fake


@pytest.fixture
def zoho():
    fake = FakeZoho()
    with patch("plane.content_review.zoho.requests.request", fake.request):
        yield fake


# Files


def png(width=1200, height=628):
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IEND", b"")


def jpeg(width=800, height=600):
    exif = b"\xff\xe1" + struct.pack(">H", 2002) + b"x" * 2000
    frame = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, height, width, 3) + b"\0" * 9
    return b"\xff\xd8" + exif + frame + b"\xff\xd9"


def gif(frames=1, width=10, height=10):
    frame = b"\x21\xf9\x04\0\0\0\0\0" + b"\x2c" + struct.pack("<HHHHB", 0, 0, width, height, 0) + b"\x02\x02\x4c\x01\0"
    return b"GIF89a" + struct.pack("<HHBBB", width, height, 0x80, 0, 0) + b"\0" * 6 + frame * frames + b"\x3b"


def mp4(seconds=60, size=100 * 1024, version=0):
    def box(name, data):
        return struct.pack(">I", len(data) + 8) + name + data

    if version:
        header = struct.pack(">IQQIQ", 1 << 24, 0, 0, 1000, seconds * 1000) + b"\0" * 80
    else:
        header = struct.pack(">IIIII", 0, 0, 0, 1000, seconds * 1000) + b"\0" * 80
    # The index comes last in many files, after all of the pictures
    return box(b"ftyp", b"isom" + b"\0" * 12) + box(b"mdat", b"\0" * size) + box(b"moov", box(b"mvhd", header))
