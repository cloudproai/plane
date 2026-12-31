# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Find the drafts linked to a work item.

Writers link a draft by adding a Plane page URL (or an outside URL, such as a slide deck) to the work item's
links, description or comments.
"""

# Python imports
import re

# Third party imports
from bs4 import BeautifulSoup

# Module imports
from plane.db.models import Issue, IssueComment, IssueLink, Page, ProjectPage

from .models import ContentPost

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
# Only the path is matched, so a link keeps working when the instance moves to another domain
_PAGE_URL = re.compile(rf"/projects/(?P<project_id>{_UUID})/pages/(?P<page_id>{_UUID})", re.IGNORECASE)

AVAILABLE = "available"
PRIVATE = "private"
UNAVAILABLE = "unavailable"


def _page_ids(text, project_id):
    """Ids of this project's pages whose URL appears in `text`."""
    return [
        match["page_id"].lower()
        for match in _PAGE_URL.finditer(text or "")
        if match["project_id"].lower() == str(project_id).lower()
    ]


def _is_web_url(url):
    return (url or "").strip().lower().startswith(("http://", "https://"))


class _Links:
    """The drafts and outside links of one work item, in the order they were found."""

    def __init__(self, project_id):
        self.project_id = project_id
        self.pages = {}
        self.external = {}
        # The links of the work item's own LinkedIn posts
        self.ignored = set()

    def add_url(self, url, title=""):
        url, title = (url or "").strip(), (title or "").strip()
        page_ids = _page_ids(url, self.project_id)
        for page_id in page_ids:
            self.pages[page_id] = self.pages.get(page_id) or title
        if not page_ids and _is_web_url(url) and url not in self.ignored:
            self.external[url] = self.external.get(url) or title

    def add_html(self, html):
        if not html:
            return
        if "<a" in html:
            for anchor in BeautifulSoup(html, "html.parser").find_all("a", href=True):
                text = anchor.get_text(" ", strip=True)
                # A page has a name of its own, so the link text is only useful for outside links
                is_page = bool(_page_ids(anchor["href"], self.project_id))
                self.add_url(anchor["href"], "" if is_page or _is_web_url(text) else text)
        # URLs that were pasted as plain text
        for page_id in _page_ids(html, self.project_id):
            self.pages.setdefault(page_id, "")


def collect_drafts(issue_ids, project_id, viewer_id=None):
    """Return `{issue_id: {"drafts": [...], "external_links": [...]}}` for work items of one project.

    A draft follows the visibility rule of Plane's own page endpoints: public, or owned by the viewer. For any
    other page only its `private` or `unavailable` status is returned, never its name.
    """
    links = {issue_id: _Links(project_id) for issue_id in issue_ids}

    # What was published is not a draft. Plane writes the link to it in a comment.
    for issue_id, url in ContentPost.all_objects.filter(issue_id__in=links).values_list("issue_id", "link"):
        links[issue_id].ignored.add(url)

    for link in (
        IssueLink.objects.filter(issue_id__in=links, project_id=project_id)
        .order_by("created_at")
        .values("issue_id", "title", "url")
    ):
        links[link["issue_id"]].add_url(link["url"], link["title"])

    for issue in Issue.objects.filter(pk__in=links, project_id=project_id).values("id", "description_html"):
        links[issue["id"]].add_html(issue["description_html"])

    # A URL in a reviewer's feedback is an example or a reference, not a draft
    for comment in (
        IssueComment.objects.filter(issue_id__in=links, project_id=project_id, content_reviews__isnull=True)
        .order_by("created_at")
        .values("issue_id", "comment_html")
    ):
        links[comment["issue_id"]].add_html(comment["comment_html"])

    linked_page_ids = {page_id for item in links.values() for page_id in item.pages}
    pages = {
        str(page["id"]): page
        for page in Page.objects.filter(
            pk__in=ProjectPage.objects.filter(project_id=project_id, page_id__in=linked_page_ids).values("page_id"),
            archived_at__isnull=True,
        ).values("id", "name", "access", "owned_by_id")
    }

    def draft(page_id, title):
        page = pages.get(page_id)
        if page is None:
            return {"page_id": page_id, "title": title, "status": UNAVAILABLE}
        if page["access"] != Page.PUBLIC_ACCESS and page["owned_by_id"] != viewer_id:
            return {"page_id": page_id, "title": title, "status": PRIVATE}
        return {"page_id": page_id, "title": title or page["name"], "status": AVAILABLE}

    return {
        issue_id: {
            "drafts": [draft(page_id, title) for page_id, title in item.pages.items()],
            "external_links": [{"url": url, "title": title} for url, title in item.external.items()],
        }
        for issue_id, item in links.items()
    }
