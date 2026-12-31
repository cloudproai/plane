# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# The stand-ins are fixtures, so tests import them and then have arguments with the same names
# ruff: noqa: F401, F811

"""The LinkedIn post editor: the text, the files, the link card, and how a post gets its review."""

import io
import zipfile
import zlib
from datetime import timedelta
from unittest.mock import patch

import pytest
import requests
from django.utils import timezone

from plane.content_review.models import ContentPost, ContentPostDraft, ContentReview
from plane.content_review.post_drafts import delete_unused_files
from plane.db.models import FileAsset, IssueComment, ProjectMember

from .content_fakes import FakeStorage, gif, jpeg, mp4, no_network, png, storage
from .test_content_review_app import (
    client_for,
    make_issue,
    make_project,
    make_user,
    reviews_url,
    send_url,
    state_name,
    submit_url,
)

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
EMPTY = {
    "text": "",
    "attachment": "",
    "files": [],
    "link_url": "",
    "link_title": "",
    "link_description": "",
}


def name_part(value):
    """Keeps the bytes of a file out of the name of its test, because some have the time in them."""
    return "file" if isinstance(value, bytes) else None


@pytest.fixture(autouse=True)
def _no_background_tasks(mock_celery):
    yield


@pytest.fixture
def project(db, workspace, create_user):
    return make_project(workspace, create_user, "PE")


@pytest.fixture
def writer(workspace, project):
    return make_user(workspace, project)


@pytest.fixture
def issue(project, writer):
    return make_issue(project, state="Writing", writers=[writer])


def draft_url(issue, suffix=""):
    return (
        f"/api/workspaces/{issue.project.workspace.slug}/projects/{issue.project_id}/issues/{issue.id}"
        f"/post-draft/{suffix}"
    )


def save(client, issue, base_version=None, **values):
    current = client.get(draft_url(issue)).data
    body = {
        **{key: current[key] for key in EMPTY},
        "base_version": current["version"] if base_version is None else base_version,
        **values,
    }
    return client.put(draft_url(issue), body, format="json")


def upload(client, issue, storage, content, file_type="image/png", kind="images", name="picture.png"):
    response = client.post(
        draft_url(issue, "files/"),
        {"attachment": kind, "name": name, "type": file_type, "size": len(content)},
        format="json",
    )
    if response.status_code != 201:
        return response
    storage.put(response.data["upload_data"]["fields"]["key"], content)
    return client.patch(draft_url(issue, f"files/{response.data['asset_id']}/"))


def add_file(client, issue, storage, content, **options):
    response = upload(client, issue, storage, content, **options)
    assert response.status_code == 200, response.data
    return response.data["asset_id"]


def office(folder, pages=None, slides=0):
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr(f"{folder}/main.xml", "<x/>")
        for number in range(slides):
            archive.writestr(f"ppt/slides/slide{number + 1}.xml", "<x/>")
        if pages is not None:
            archive.writestr(
                "docProps/app.xml",
                '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
                f"<Pages>{pages}</Pages></Properties>",
            )
    return file.getvalue()


def pdf(pages, compressed=False):
    objects = b"\n".join(b"<< /Type /Page /Parent 2 0 R >>" for _ in range(pages))
    if compressed:
        objects = zlib.compress(objects)
        return b"%PDF-1.5\n5 0 obj << /Type /ObjStm /Filter /FlateDecode >> stream\n" + objects + b"\nendstream endobj"
    return b"%PDF-1.4\n2 0 obj << /Type /Pages /Count 1 >> endobj\n" + objects


@pytest.mark.contract
class TestWritePost:
    def test_a_post_starts_empty_and_is_saved(self, writer, issue):
        client = client_for(writer)
        start = client.get(draft_url(issue)).data
        assert (start["text"], start["version"], start["lock"], start["is_approved"]) == ("", "", None, False)

        response = save(client, issue, text="Hello 👋 #cloud\n\n")

        assert response.status_code == 200
        assert response.data["text"] == "Hello 👋 #cloud\n\n"
        assert response.data["version"]
        assert ContentPostDraft.objects.get().project_id == issue.project_id

    def test_a_change_by_someone_else_is_never_overwritten(self, session_client, writer, issue):
        old = save(client_for(writer), issue, text="First").data["version"]
        save(session_client, issue, text="Second")

        response = save(client_for(writer), issue, base_version=old, text="Third")

        assert (response.status_code, response.data["code"]) == (409, "draft_changed")
        assert ContentPostDraft.objects.get().text == "Second"

    def test_the_same_post_has_the_same_version(self, writer, issue):
        client = client_for(writer)
        first = save(client, issue, text="A").data["version"]
        assert save(client, issue, text="B").data["version"] != first
        assert save(client, issue, text="A").data["version"] == first

    def test_linkedin_takes_3000_characters(self, writer, issue):
        client = client_for(writer)
        assert save(client, issue, text="👋" * 3000).status_code == 200
        assert save(client, issue, text="x" * 3001).status_code == 400

    def test_only_what_belongs_to_the_attachment_is_kept(self, writer, issue):
        client = client_for(writer)
        save(client, issue, text="A", attachment="link", link_url="https://example.com", link_title="T")

        data = save(client, issue, attachment="").data

        assert (data["link_url"], data["link_title"]) == ("", "")

    @pytest.mark.parametrize("url", ["javascript:alert(1)", "ftp://example.com/x", "not a link"])
    def test_a_link_has_to_be_a_web_page(self, writer, issue, url):
        assert save(client_for(writer), issue, attachment="link", link_url=url).status_code == 400

    def test_guests_only_see_what_the_work_item_shows_them(self, workspace, project, issue, writer):
        save(client_for(writer), issue, text="Secret")
        guest = make_user(workspace, project, role=5)
        assert client_for(guest).get(draft_url(issue)).status_code == 403
        assert save_as_guest(guest, issue).status_code == 403

    def test_people_from_other_projects_see_nothing(self, workspace, issue):
        stranger = make_user(workspace)
        assert client_for(stranger).get(draft_url(issue)).status_code == 403

    def test_a_published_post_stays_as_it_was(self, session_client, project, writer, issue):
        save(client_for(writer), issue, text="Done")
        review = ContentReview.objects.create(project=project, issue=issue, score=8, decision="approved")
        ContentPost.objects.create(
            project=project,
            issue=issue,
            review=review,
            writer=writer,
            published_at=timezone.now(),
            link="https://www.linkedin.com/feed/update/urn:li:share:7400000000000000001/",
            link_key="share:7400000000000000001",
            points=15,
            weekly_limit=5,
        )

        response = save(session_client, issue, text="Changed")

        assert (response.status_code, response.data["code"]) == (409, "post_published")


def save_as_guest(guest, issue):
    body = {**EMPTY, "base_version": "", "text": "Mine"}
    return client_for(guest).put(draft_url(issue), body, format="json")


@pytest.mark.contract
class TestFiles:
    def test_images_keep_their_order_and_descriptions(self, writer, issue, storage):
        client = client_for(writer)
        first = add_file(client, issue, storage, png(1200, 628))
        second = add_file(client, issue, storage, jpeg(800, 600), file_type="image/jpeg", name="b.jpg")

        data = save(
            client,
            issue,
            text="Look",
            attachment="images",
            files=[{"asset_id": second, "alt_text": "A chart"}, {"asset_id": first}],
        ).data

        assert [(file["name"], file["width"], file["alt_text"]) for file in data["files"]] == [
            ("b.jpg", 800, "A chart"),
            ("picture.png", 1200, ""),
        ]

    @pytest.mark.parametrize(
        "content,file_type,kind,code",
        [
            (png(7000, 6000), "image/png", "images", "too_many_pixels"),
            (b"<svg onload=alert(1)>", "image/png", "images", "file_unreadable"),
            (jpeg()[:100], "image/jpeg", "images", "file_unreadable"),
            (gif(frames=251), "image/gif", "images", "too_many_frames"),
            (mp4(seconds=2), "video/mp4", "video", "video_too_short"),
            (mp4(seconds=1801), "video/mp4", "video", "video_too_long"),
            (mp4(seconds=0), "video/mp4", "video", "no_duration"),
            (mp4(size=1000), "video/mp4", "video", "too_small"),
            (b"\0" * 90_000, "video/mp4", "video", "file_unreadable"),
            (pdf(301), "application/pdf", "document", "too_many_pages"),
            (pdf(301, compressed=True), "application/pdf", "document", "too_many_pages"),
            (office("ppt", slides=301), PPTX, "document", "too_many_pages"),
            (office("word", pages=301), DOCX, "document", "too_many_pages"),
            (office("xl"), DOCX, "document", "file_unreadable"),
            (b"PK not a zip", DOCX, "document", "file_unreadable"),
            (b"MZ", "application/msword", "document", "file_unreadable"),
            (png(), "image/webp", "images", "wrong_type"),
            (png(), "image/png", "video", "wrong_type"),
        ],
        ids=name_part,
    )
    def test_a_file_linkedin_would_refuse_is_refused_at_once(
        self,
        writer,
        issue,
        storage,
        content,
        file_type,
        kind,
        code,
    ):
        response = upload(client_for(writer), issue, storage, content, file_type=file_type, kind=kind)

        assert (response.status_code, response.data["code"]) == (400, code)
        # Nothing is left behind
        assert not storage.files
        assert not FileAsset.all_objects.exists()

    @pytest.mark.parametrize(
        "content,file_type,kind,detail",
        [
            (png(6000, 6000), "image/png", "images", ("width", 6000)),
            (gif(frames=250), "image/gif", "images", ("height", 10)),
            (mp4(seconds=3), "video/mp4", "video", ("seconds", 3.0)),
            (mp4(seconds=1800, version=1), "video/mp4", "video", ("seconds", 1800.0)),
            (pdf(300), "application/pdf", "document", ("pages", 300)),
            (pdf(12, compressed=True), "application/pdf", "document", ("pages", 12)),
            (office("ppt", slides=300), PPTX, "document", ("pages", 300)),
            (office("word", pages=9), DOCX, "document", ("pages", 9)),
            (office("word"), DOCX, "document", ("pages", None)),
            (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "application/msword", "document", ("pages", None)),
        ],
        ids=name_part,
    )
    def test_a_file_within_the_limits_is_accepted(
        self,
        writer,
        issue,
        storage,
        content,
        file_type,
        kind,
        detail,
    ):
        response = upload(client_for(writer), issue, storage, content, file_type=file_type, kind=kind)
        assert response.status_code == 200, response.data
        assert response.data[detail[0]] == detail[1]

    def test_a_large_file_is_refused_before_it_is_uploaded(self, writer, issue, storage):
        body = {"attachment": "video", "name": "a.mp4", "type": "video/mp4", "size": 500 * 1024 * 1024 + 1}
        response = client_for(writer).post(draft_url(issue, "files/"), body, format="json")
        assert (response.status_code, response.data["code"]) == (400, "too_large")

    def test_reading_a_video_takes_a_few_small_reads(self, writer, issue, storage):
        upload(client_for(writer), issue, storage, mp4(size=5_000_000), file_type="video/mp4", kind="video")
        assert storage.reads < 10

    def test_a_post_has_at_most_20_images(self, writer, issue, storage):
        client = client_for(writer)
        files = [{"asset_id": add_file(client, issue, storage, png())} for _ in range(21)]
        response = save(client, issue, attachment="images", files=files)
        assert (response.status_code, response.data["code"]) == (400, "too_many_files")
        assert save(client, issue, attachment="images", files=files[:20]).status_code == 200

    def test_files_of_other_work_items_and_unchecked_files_are_refused(self, writer, project, issue, storage):
        client = client_for(writer)
        other = add_file(client, make_issue(project, state="Writing"), storage, png())
        unchecked = client.post(
            draft_url(issue, "files/"),
            {"attachment": "images", "name": "a.png", "type": "image/png", "size": 10},
            format="json",
        ).data["asset_id"]
        for asset_id in (other, unchecked):
            response = save(client, issue, attachment="images", files=[{"asset_id": asset_id}])
            assert (response.status_code, response.data["code"]) == (400, "invalid_file")

    def test_a_video_cannot_be_used_as_an_image(self, writer, issue, storage):
        client = client_for(writer)
        video = add_file(client, issue, storage, mp4(), file_type="video/mp4", kind="video")
        assert save(client, issue, attachment="images", files=[{"asset_id": video}]).data["code"] == "invalid_file"

    def test_files_can_be_seen_and_downloaded(self, writer, workspace, project, issue, storage):
        client = client_for(writer)
        url = draft_url(issue, f"files/{add_file(client, issue, storage, png())}/")
        assert client.get(url).url.endswith("?inline")
        assert client.get(f"{url}?download=1").url.endswith("?attachment")
        guest = make_user(workspace, project, role=5)
        assert client_for(guest).get(url).status_code == 403

    def test_files_that_no_post_uses_are_deleted_after_a_day(self, writer, issue, storage):
        client = client_for(writer)
        used, unused, new = (add_file(client, issue, storage, png()) for _ in range(3))
        save(client, issue, attachment="images", files=[{"asset_id": used}])
        FileAsset.objects.filter(pk__in=[used, unused]).update(created_at=timezone.now() - timedelta(days=2))

        delete_unused_files(older_than=timedelta(days=1))

        assert {str(pk) for pk in FileAsset.all_objects.values_list("id", flat=True)} == {used, new}
        assert len(storage.files) == 2


@pytest.mark.contract
class TestLinkCard:
    HTML = b"""<html><head><title>Plain title</title><meta property="og:title" content="A &amp; B">
        <meta name="description" content="What it
        says"><meta property="og:image" content="/card.png"></head></html>"""

    def read(self, client, issue, pages, url="https://example.com/post"):
        def fetch(method, address, **options):
            if address not in pages:
                raise requests.ConnectionError("no answer")
            response = requests.Response()
            response.status_code, response.raw = 200, io.BytesIO(pages[address])
            return response, address

        with patch("plane.content_review.link_card.pinned_fetch_following_redirects", fetch):
            return client.post(draft_url(issue, "link/"), {"url": url}, format="json")

    def test_the_card_comes_from_the_page(self, writer, issue, storage):
        pages = {"https://example.com/post": self.HTML, "https://example.com/card.png": png(1200, 628)}

        response = self.read(client_for(writer), issue, pages)

        assert response.status_code == 200
        assert (response.data["title"], response.data["description"]) == ("A & B", "What it says")
        assert response.data["file"]["width"] == 1200
        assert len(storage.files) == 1

    def test_a_page_without_a_usable_picture_has_a_card_without_one(self, writer, issue, storage):
        pages = {"https://example.com/post": self.HTML, "https://example.com/card.png": b"RIFF....WEBP"}
        assert self.read(client_for(writer), issue, pages).data["file"] is None

    def test_a_page_that_does_not_answer(self, writer, issue):
        response = self.read(client_for(writer), issue, {})
        assert (response.status_code, response.data["code"]) == (400, "page_not_read")

    @pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://169.254.169.254/latest/", "http://localhost:8000/"])
    def test_addresses_inside_the_network_are_never_read(self, writer, issue, url):
        response = client_for(writer).post(draft_url(issue, "link/"), {"url": url}, format="json")
        assert response.status_code == 400


@pytest.mark.contract
class TestReviewPost:
    def send(self, client, issue):
        return client.post(send_url(issue.project, issue))

    def approve(self, client, issue, version, **values):
        body = {"score": 8, "decision": "approved", "feedback": "", "post_version": version, **values}
        return client.post(submit_url(issue.project, issue), body, format="json")

    def test_a_post_in_the_editor_counts_as_a_draft(self, writer, issue):
        client = client_for(writer)
        assert self.send(client, issue).data["code"] == "no_draft"
        save(client, issue, text="Ready")
        assert self.send(client, issue).status_code == 200
        assert state_name(issue) == "In Review"

    @pytest.mark.parametrize(
        "values,code",
        [
            ({"attachment": "link", "link_url": "https://example.com"}, "text_missing"),
            ({"text": "Hi", "attachment": "images"}, "files_missing"),
            ({"text": "Hi", "attachment": "link", "link_url": "https://example.com"}, "link_missing"),
        ],
    )
    def test_an_incomplete_post_cannot_be_sent(self, writer, issue, values, code):
        client = client_for(writer)
        save(client, issue, **values)
        assert self.send(client, issue).data["code"] == code

    def test_reviewers_see_the_post_and_approve_that_version(self, session_client, writer, issue):
        client = client_for(writer)
        version = save(client, issue, text="Ready").data["version"]
        self.send(client, issue)

        queue = session_client.get(reviews_url(issue.project, "queue/")).data
        assert (queue[0]["post"]["text"], queue[0]["post"]["version"]) == ("Ready", version)

        assert self.approve(session_client, issue, version).status_code == 201
        data = client.get(draft_url(issue)).data
        assert (data["is_approved"], data["is_changed_since_approval"]) == (True, False)
        assert ContentReview.objects.get().post_version == version

    @pytest.mark.parametrize("seen", ["old", "none"])
    def test_a_post_that_changed_during_the_review_is_not_approved(self, session_client, writer, issue, seen):
        client = client_for(writer)
        version = save(client, issue, text="Ready").data["version"]
        self.send(client, issue)
        save(client, issue, text="Something else")

        response = self.approve(session_client, issue, version if seen == "old" else "")

        assert (response.status_code, response.data["code"]) == (409, "post_changed")
        assert state_name(issue) == "In Review"

    def test_a_change_after_the_approval_needs_a_new_review(self, session_client, writer, issue):
        client = client_for(writer)
        version = save(client, issue, text="Ready").data["version"]
        self.send(client, issue)
        self.approve(session_client, issue, version)
        assert self.send(client, issue).data["code"] == "already_finished"

        assert save(client, issue, text="Better").data["is_changed_since_approval"] is True

        # It cannot go out by hand either
        states = {state.name: state for state in issue.project.project_state.all()}
        url = f"/api/workspaces/{issue.project.workspace.slug}/projects/{issue.project_id}/issues/{issue.id}/"
        response = client.patch(url, {"state_id": str(states["Published"].id)}, format="json")
        assert response.status_code == 400
        assert "changed_after_approval" in str(response.data)
        assert self.send(client, issue).status_code == 200
        assert state_name(issue) == "In Review"

    def test_work_can_be_reviewed_without_a_post_in_the_editor(self, session_client, issue, project):
        issue.state = project.project_state.get(name="In Review")
        issue.save()
        assert self.approve(session_client, issue, "").status_code == 201

    def test_the_link_to_the_published_post_is_not_a_draft(self, writer, project, issue):
        link = "https://www.linkedin.com/feed/update/urn:li:share:7400000000000000001/"
        review = ContentReview.objects.create(project=project, issue=issue, score=8, decision="changes_requested")
        post = ContentPost.objects.create(
            project=project,
            issue=issue,
            review=review,
            writer=writer,
            published_at=timezone.now(),
            link=link,
            link_key="share:7400000000000000001",
            points=15,
            weekly_limit=5,
        )
        IssueComment.objects.create(project=project, issue=issue, comment_html=f'<p><a href="{link}">{link}</a></p>')
        post.delete()
        assert self.send(client_for(writer), issue).data["code"] == "no_draft"

    def test_members_who_left_the_project_cannot_write(self, workspace, project, issue):
        member = make_user(workspace, project)
        ProjectMember.objects.filter(member=member).update(is_active=False)
        assert client_for(member).put(draft_url(issue), {**EMPTY, "base_version": ""}, format="json").status_code == 403
