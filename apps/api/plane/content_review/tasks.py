# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The background jobs of the content reviews. `plane/celery.py` has their times."""

# Python imports
from datetime import timedelta

# Third party imports
from celery import shared_task

# Module imports
from plane.utils.exception_logger import log_exception

from . import linkedin_sync, post_drafts, publishing, zoho
from .models import LinkedInConnection, LinkedInPublication, ZohoConnection


@shared_task
def publish_linkedin_post(publication_id):
    publishing.publish(publication_id)


@shared_task
def sync_linkedin(project_id):
    if LinkedInConnection.objects.filter(project_id=project_id, project__deleted_at__isnull=True).exists():
        publishing.finish_all(project_id)
        linkedin_sync.sync(project_id)


@shared_task
def sync_all_linkedin():
    """Every hour. Projects that were never connected, or that disconnected, have nothing to look at."""
    publishing.settle_stuck(LinkedInPublication.objects.all())
    connections = LinkedInConnection.objects.exclude(access_token="")
    for project_id in connections.order_by("project_id").values_list("project_id", flat=True).distinct():
        _run(sync_linkedin, project_id)


@shared_task
def sync_zoho(connection_id):
    connection = ZohoConnection.objects.filter(pk=connection_id, project__deleted_at__isnull=True).first()
    if connection:
        zoho.sync(connection)


@shared_task
def sync_all_zoho():
    """Every hour, but each project has its turn once a day."""
    for connection in ZohoConnection.objects.exclude(refresh_token=""):
        if zoho.is_due(connection):
            _run(sync_zoho, connection.id)


def _run(task, pk):
    # One after the other, in this process. The problems of one project are not the problems of the next one.
    try:
        task(pk)
    except Exception as error:
        log_exception(error)


@shared_task
def clean_up_content():
    linkedin_sync.delete_old_numbers()
    post_drafts.delete_unused_files(older_than=timedelta(days=1))
