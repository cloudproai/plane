# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.urls import path

from .views import (
    ContentReviewHistoryEndpoint,
    ContentReviewQueueEndpoint,
    ContentReviewSettingsEndpoint,
    ContentReviewSubmitEndpoint,
    ContentReviewSummaryEndpoint,
    SendForReviewEndpoint,
)

urlpatterns = [
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/content-reviews/",
        ContentReviewHistoryEndpoint.as_view(),
        name="content-review-history",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/content-reviews/queue/",
        ContentReviewQueueEndpoint.as_view(),
        name="content-review-queue",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/content-reviews/settings/",
        ContentReviewSettingsEndpoint.as_view(),
        name="content-review-settings",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/content-reviews/summary/",
        ContentReviewSummaryEndpoint.as_view(),
        name="content-review-summary",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/issues/<uuid:pk>/content-review/",
        ContentReviewSubmitEndpoint.as_view(),
        name="content-review-submit",
    ),
    path(
        "workspaces/<str:slug>/projects/<uuid:project_id>/issues/<uuid:pk>/send-for-review/",
        SendForReviewEndpoint.as_view(),
        name="content-review-send",
    ),
]
