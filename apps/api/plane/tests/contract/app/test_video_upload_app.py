# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Contract tests for videos in descriptions, comments and pages, and for their size limit in God Mode."""

from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core.cache import cache
from rest_framework import status

from plane.bgtasks.copy_s3_object import copy_s3_objects_of_description_and_assets
from plane.bgtasks.page_transaction_task import extract_all_components
from plane.db.models import FileAsset, Issue, ProjectMember
from plane.license.models import Instance, InstanceConfiguration
from plane.tests.factories import ProjectFactory
from plane.utils.content_validator import validate_html_content

MB = 1024 * 1024
ENTITY = FileAsset.EntityTypeContext


@pytest.fixture
def project(db, workspace, create_user):
    project = ProjectFactory(workspace=workspace, identifier="VID")
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    return project


@pytest.fixture
def upload(session_client, workspace, project):
    """Asks for an upload. Returns the response, and the size that the storage was told to accept."""

    def ask(route="project", entity_type=ENTITY.ISSUE_DESCRIPTION, type="video/mp4", size=20 * MB):
        url = f"/api/assets/v2/workspaces/{workspace.slug}/"
        if route == "project":
            url += f"projects/{project.id}/"
        data = {"name": "demo.mp4", "type": type, "size": size, "entity_type": entity_type, "entity_identifier": ""}
        with patch("plane.app.views.asset.v2.S3Storage") as storage:
            sign = storage.return_value.generate_presigned_post
            sign.return_value = {}
            response = session_client.post(url, data, format="json")
            return response, sign.call_args.kwargs["file_size"] if sign.called else None

    return ask


def save_limit(value):
    InstanceConfiguration.objects.update_or_create(
        key="VIDEO_SIZE_LIMIT_MB", defaults={"value": value, "category": "VIDEO"}
    )


@pytest.mark.contract
@pytest.mark.django_db
class TestVideoUpload:
    @pytest.mark.parametrize("route", ["workspace", "project"])
    @pytest.mark.parametrize(
        "entity_type",
        [
            ENTITY.ISSUE_DESCRIPTION,
            ENTITY.DRAFT_ISSUE_DESCRIPTION,
            ENTITY.COMMENT_DESCRIPTION,
            ENTITY.PAGE_DESCRIPTION,
        ],
    )
    def test_the_editor_takes_videos_above_the_limit_of_other_files(self, upload, settings, route, entity_type):
        settings.FILE_SIZE_LIMIT = 5 * MB

        response, size = upload(route, entity_type)

        assert response.status_code == status.HTTP_200_OK, response.data
        assert size == 20 * MB
        assert FileAsset.objects.get(id=response.data["asset_id"]).attributes["type"] == "video/mp4"

    @pytest.mark.parametrize("type", ["video/mp4", "video/x-m4v", "video/quicktime", "video/webm"])
    def test_kinds_that_browsers_play(self, upload, type):
        assert upload(type=type)[0].status_code == status.HTTP_200_OK

    @pytest.mark.parametrize("type", ["video/x-msvideo", "video/x-ms-wmv", "text/html", "image/svg+xml"])
    def test_other_kinds_are_refused(self, upload, type):
        assert upload(type=type)[0].status_code == status.HTTP_400_BAD_REQUEST
        assert not FileAsset.objects.exists()

    @pytest.mark.parametrize("route", ["workspace", "project"])
    def test_a_logo_or_a_cover_cannot_be_a_video(self, upload, route):
        assert upload(route, ENTITY.WORKSPACE_LOGO)[0].status_code == status.HTTP_400_BAD_REQUEST
        assert upload(route, ENTITY.PROJECT_COVER)[0].status_code == status.HTTP_400_BAD_REQUEST

    def test_images_keep_the_limit_of_other_files(self, upload, settings):
        settings.FILE_SIZE_LIMIT = 5 * MB

        assert upload(type="image/png")[1] == 5 * MB

    @pytest.mark.parametrize(
        ("saved", "limit"), [("30", 30), ("9999", 500), ("0", 1), ("", 100), ("many", 100), (None, 100)]
    )
    def test_the_limit_comes_from_god_mode(self, upload, saved, limit):
        save_limit(saved)

        assert upload(size=9999 * MB)[1] == limit * MB

    def test_the_web_app_gets_the_limit(self, api_client, settings):
        # not the cache that the tests share with the app
        settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
        cache.clear()
        Instance.objects.create(
            instance_name="Test", instance_id="test", current_version="1", last_checked_at="2026-01-01T00:00Z"
        )
        save_limit("30")

        assert api_client.get("/api/instances/").data["config"]["video_size_limit"] == 30 * MB


@pytest.mark.contract
@pytest.mark.django_db
class TestVideoInContent:
    def test_the_video_is_kept_when_content_is_saved(self):
        html = '<video-component id="a" src="b" name="demo.mp4" status="uploaded" onclick="x()"></video-component>'

        is_valid, _, clean = validate_html_content(html)

        assert is_valid
        assert "video-component" in clean and 'src="b"' in clean and 'name="demo.mp4"' in clean
        assert "onclick" not in clean

    def test_a_copy_of_the_description_gets_its_own_files(self, workspace, project, create_user):
        assets = [
            FileAsset.objects.create(
                attributes={"name": name, "type": type, "size": 1},
                asset=f"{workspace.id}/{uuid4().hex}-{name}",
                size=1,
                workspace=workspace,
                project=project,
                entity_type=ENTITY.ISSUE_DESCRIPTION,
                is_uploaded=True,
            )
            for name, type in (("a.png", "image/png"), ("b.mp4", "video/mp4"))
        ]
        issue = Issue.objects.create(
            name="Copy",
            project=project,
            workspace=workspace,
            description_html=(
                f'<image-component src="{assets[0].id}"></image-component>'
                f'<video-component src="{assets[1].id}"></video-component>'
            ),
        )

        with (
            patch("plane.bgtasks.copy_s3_object.S3Storage") as storage,
            patch("plane.bgtasks.copy_s3_object.sync_with_external_service", return_value={}),
        ):
            copy_s3_objects_of_description_and_assets("ISSUE", str(issue.id), str(project.id), "test", create_user.id)

        issue.refresh_from_db()
        assert storage.return_value.copy_object.call_count == 2
        for asset in assets:
            copy = FileAsset.objects.exclude(id=asset.id).get(attributes__name=asset.attributes["name"])
            assert str(copy.id) in issue.description_html
            assert str(asset.id) not in issue.description_html

    def test_the_history_of_a_page_knows_its_videos(self):
        found = extract_all_components('<video-component id="a" src="b"></video-component>')

        assert found["video-component"] == [{"id": "a", "src": "b"}]
