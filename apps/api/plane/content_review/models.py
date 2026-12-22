# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Django imports
from django.conf import settings
from django.db import models

# Module imports
from plane.db.models.project import ProjectBaseModel

MIN_SCORE = 1
MAX_SCORE = 10
# A draft can only be approved with at least this score
MIN_APPROVAL_SCORE = 5


class ReviewDecision(models.TextChoices):
    APPROVED = "approved", "Approved"
    CHANGES_REQUESTED = "changes_requested", "Changes requested"


class ContentReview(ProjectBaseModel):
    """One row per review of a work item's draft. Rows are only ever added, never edited."""

    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, related_name="content_reviews")
    # A work item can link more than one draft, and one review covers all of them
    pages = models.ManyToManyField("db.Page", blank=True, related_name="content_reviews")
    # The assignees at the time of the review
    writers = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="content_reviews_received")
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="content_reviews_given"
    )
    # The comment that shows this review on the work item
    comment = models.ForeignKey(
        "db.IssueComment", on_delete=models.SET_NULL, null=True, blank=True, related_name="content_reviews"
    )
    score = models.PositiveSmallIntegerField()
    decision = models.CharField(max_length=20, choices=ReviewDecision.choices)
    feedback = models.TextField(blank=True)

    class Meta:
        verbose_name = "Content Review"
        verbose_name_plural = "Content Reviews"
        db_table = "content_reviews"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["project", "-created_at"], name="content_review_project_idx")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(score__gte=MIN_SCORE, score__lte=MAX_SCORE),
                name="content_review_score_in_range",
            ),
            models.CheckConstraint(
                condition=models.Q(decision__in=ReviewDecision.values),
                name="content_review_decision_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(decision=ReviewDecision.APPROVED) | models.Q(score__gte=MIN_APPROVAL_SCORE),
                name="content_review_approval_score",
            ),
        ]

    def __str__(self):
        return f"{self.issue_id} {self.score}/{MAX_SCORE} {self.decision}"


class ContentReviewSettings(ProjectBaseModel):
    """The states a project admin chose for each step of a review. Without a row, states are matched by name."""

    # No reverse accessors: a deleted state is noticed when the settings are read
    in_review_state = models.ForeignKey("db.State", on_delete=models.SET_NULL, null=True, related_name="+")
    ready_to_publish_state = models.ForeignKey("db.State", on_delete=models.SET_NULL, null=True, related_name="+")
    changes_requested_state = models.ForeignKey("db.State", on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        verbose_name = "Content Review Settings"
        verbose_name_plural = "Content Review Settings"
        db_table = "content_review_settings"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["project"],
                condition=models.Q(deleted_at__isnull=True),
                name="content_review_settings_one_per_project",
            )
        ]

    def __str__(self):
        return f"Review settings of {self.project_id}"
