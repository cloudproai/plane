# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Nested pages: parent validation and descendant lookups for project pages."""

# Python imports
import uuid

# Django imports
from django.db import connection

# Module imports
from plane.db.models import Page


def get_descendant_page_ids(page_id):
    """Return the ids (as strings) of every page below `page_id` in the page tree.

    UNION (not UNION ALL) stops the walk if the data already contains a loop.
    """
    sql = """
    WITH RECURSIVE descendants AS (
        SELECT id FROM pages WHERE parent_id = %s
        UNION
        SELECT pages.id FROM pages JOIN descendants ON pages.parent_id = descendants.id
    )
    SELECT id FROM descendants;
    """
    with connection.cursor() as cursor:
        cursor.execute(sql, [str(page_id)])
        return {str(row[0]) for row in cursor.fetchall()}


def validate_page_parent(parent_id, slug, project_id, user, page_id=None):
    """Check that `parent_id` can be the parent of a page in this project.

    `page_id` is the page being moved (None when creating a page).
    Returns an error message, or None when the parent is valid. An empty
    parent (None or "") is valid: it puts the page at the top level.
    """
    if parent_id in (None, ""):
        return None

    try:
        parent_uuid = uuid.UUID(str(parent_id))
    except ValueError:
        return "Invalid parent page."

    parent = Page.objects.filter(
        pk=parent_uuid,
        workspace__slug=slug,
        project_pages__project_id=project_id,
        project_pages__deleted_at__isnull=True,
    ).first()

    # A private page of someone else is reported as missing, so its existence is not revealed
    if parent is None or (parent.access == Page.PRIVATE_ACCESS and parent.owned_by_id != user.id):
        return "Parent page not found in this project."

    if parent.archived_at:
        return "A page cannot be added under an archived page."

    if page_id is not None:
        if str(parent.id) == str(page_id):
            return "A page cannot be its own parent."
        if str(parent.id) in get_descendant_page_ids(page_id):
            return "A page cannot be moved under one of its own sub-pages."

    return None
