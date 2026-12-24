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
# The lowest score for an approval, until a project admin chooses another one
DEFAULT_APPROVAL_SCORE = 5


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
    # Work that was approved came back, and the reviewer only checked what changed. `score` is still the one of the
    # approval, so it does not count again.
    is_check = models.BooleanField(default=False)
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
        ]

    def __str__(self):
        return f"{self.issue_id} {self.score}/{MAX_SCORE} {self.decision}"


class ContentReviewSettings(ProjectBaseModel):
    """What a project admin chose for reviews. `read_review_settings` has the defaults for projects without a row."""

    # No reverse accessors: a deleted state is noticed when the settings are read
    in_review_state = models.ForeignKey("db.State", on_delete=models.SET_NULL, null=True, related_name="+")
    ready_to_publish_state = models.ForeignKey("db.State", on_delete=models.SET_NULL, null=True, related_name="+")
    changes_requested_state = models.ForeignKey("db.State", on_delete=models.SET_NULL, null=True, related_name="+")
    # The only people who may score drafts. While nobody here can review, the project's admins do.
    reviewers = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="+")
    min_approval_score = models.PositiveSmallIntegerField(default=DEFAULT_APPROVAL_SCORE)
    # Only approved work gets these states. While there are none, everyone can move work anywhere.
    approval_states = models.ManyToManyField("db.State", blank=True, related_name="+")
    # Whether project admins may put work in those states without a review
    admins_can_skip_review = models.BooleanField(default=True)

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
