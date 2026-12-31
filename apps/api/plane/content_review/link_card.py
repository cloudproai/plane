# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The title, description and picture of a web page, for the card that LinkedIn shows for a link."""

# Python imports
import io
from urllib.parse import urljoin

# Third party imports
import requests
from bs4 import BeautifulSoup

# Module imports
from plane.settings.storage import S3Storage
from plane.utils.url_security import pinned_fetch_following_redirects, read_capped_body

from .models import PostAttachment
from .post_drafts import create_file, finish_upload
from .post_files import GIF, JPEG, MB, PNG
from .services import ReviewError

_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Plane link preview)", "Accept-Language": "en"}
_TIMEOUT = 8
_MAX_PAGE, _MAX_PICTURE = 2 * MB, 10 * MB
_SIGNATURES = {b"\xff\xd8\xff": (JPEG, "jpg"), b"\x89PNG": (PNG, "png"), b"GIF8": (GIF, "gif")}


def _fetch(url, max_bytes):
    """Only addresses on the public internet are fetched, and never more than `max_bytes`."""
    response, final_url = pinned_fetch_following_redirects("GET", url, headers=_HEADERS, timeout=_TIMEOUT, stream=True)
    content, is_cut = read_capped_body(response, max_bytes, _TIMEOUT)
    if not response.ok:
        raise ValueError(f"The page answered with status {response.status_code}")
    return content, is_cut, final_url


def read_link(*, issue, url, user):
    """What the web page says about itself. The writer can change all of it."""
    try:
        content, _, final_url = _fetch(url, _MAX_PAGE)
    except (requests.RequestException, ValueError, RuntimeError) as error:
        raise ReviewError("page_not_read", "The web page could not be read", 400) from error
    page = BeautifulSoup(content, "html.parser")

    def meta(*names):
        for name in names:
            tag = page.find("meta", attrs={"property": name}) or page.find("meta", attrs={"name": name})
            if tag and (tag.get("content") or "").strip():
                return " ".join(tag["content"].split())
        return ""

    title = meta("og:title", "twitter:title") or (" ".join(page.title.get_text().split()) if page.title else "")
    picture = meta("og:image:secure_url", "og:image", "twitter:image")
    return {
        "title": title[:400],
        "description": meta("og:description", "twitter:description", "description")[:4000],
        "file": _save_picture(issue, urljoin(final_url, picture), user) if picture else None,
    }


def _save_picture(issue, url, user):
    """Keep a copy, because LinkedIn wants the picture itself. None when it has a type LinkedIn does not take."""
    try:
        content, is_cut, _ = _fetch(url, _MAX_PICTURE)
    except (requests.RequestException, ValueError, RuntimeError):
        return None
    found = next((kind for start, kind in _SIGNATURES.items() if content.startswith(start)), None)
    if is_cut or not found:
        return None
    file_type, extension = found
    asset = create_file(issue, PostAttachment.LINK.value, f"picture.{extension}", file_type, len(content), user)
    if not S3Storage().upload_file(io.BytesIO(content), asset.asset.name, extra_args={"ContentType": file_type}):
        return None
    try:
        return finish_upload(asset)
    except ReviewError:
        return None
