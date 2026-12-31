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
DEFAULT_APPROVAL_SCORE = 6
# How many of a writer's posts earn points in one week, until a project admin chooses another number
DEFAULT_WEEKLY_LIMIT = 5
# When the leaderboard gets its new numbers each day, as a full hour in Nepal
DEFAULT_REFRESH_HOUR = 9


def default_score_points():
    """The points a post earns for its review score. The first number is for a score of 1, the last for a 10."""
    return [0, 0, 0, 0, 0, 10, 15, 15, 20, 20]


def default_impression_points():
    """The points for a post's impressions, one number per level of `linkedin_points.IMPRESSION_LEVELS`."""
    return [0, 5, 10, 20, 35, 50]


def default_engagement_points():
    """The points for a post's engagement rate, one number per level of `linkedin_points.ENGAGEMENT_LEVELS`."""
    return [0, 5, 10, 15]


def default_lead_points():
    """The points of a lead whose discovery call is booked, and what it earns in total once the call is held."""
    return [10, 50]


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
    # The version of the LinkedIn post that was reviewed, empty when there was none in the editor
    post_version = models.CharField(max_length=64, blank=True, default="")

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
    # Approved work in this state is on LinkedIn, so it can earn points once its post is linked
    published_state = models.ForeignKey("db.State", on_delete=models.SET_NULL, null=True, related_name="+")
    score_points = models.JSONField(default=default_score_points)
    weekly_limit = models.PositiveSmallIntegerField(default=DEFAULT_WEEKLY_LIMIT)
    impression_points = models.JSONField(default=default_impression_points)
    engagement_points = models.JSONField(default=default_engagement_points)
    lead_points = models.JSONField(default=default_lead_points)
    # When the leaderboard gets its new numbers each day, as a full hour in Nepal
    refresh_hour = models.PositiveSmallIntegerField(default=DEFAULT_REFRESH_HOUR)
    # The last refresh before an admin chose another hour. What the board showed by then stays there.
    refreshed_before_change = models.DateTimeField(null=True)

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


class ContentPost(ProjectBaseModel):
    """
    The LinkedIn post of an approved work item, which earns points for its writer. The points and the weekly limit
    are the ones of the day the post was linked, so that changing the rules never changes points already earned.
    """

    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, related_name="content_posts")
    # The approval that made the work item ready to publish
    review = models.ForeignKey(ContentReview, on_delete=models.CASCADE, related_name="posts")
    writer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="content_posts"
    )
    # When the work item moved to the published state. It decides in which week the post counts.
    published_at = models.DateTimeField()
    # As it was pasted. It may not contain the id that LinkedIn's statistics need.
    link = models.URLField(max_length=2000)
    # The part of the link that identifies the post, which is the same for every way to link to it
    link_key = models.CharField(max_length=64)
    points = models.PositiveSmallIntegerField()
    weekly_limit = models.PositiveSmallIntegerField()
    # The same post as Plane found it on the LinkedIn page. Its numbers earn the other points.
    page_post = models.ForeignKey(
        "content_review.LinkedInPost", on_delete=models.SET_NULL, null=True, blank=True, related_name="content_posts"
    )

    class Meta:
        verbose_name = "Content Post"
        verbose_name_plural = "Content Posts"
        db_table = "content_posts"
        ordering = ("-published_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["issue"],
                condition=models.Q(deleted_at__isnull=True),
                name="content_post_one_per_issue",
            ),
            models.UniqueConstraint(
                fields=["workspace", "link_key"],
                condition=models.Q(deleted_at__isnull=True),
                name="content_post_link_used_once",
            ),
            models.UniqueConstraint(
                fields=["page_post"],
                condition=models.Q(deleted_at__isnull=True, page_post__isnull=False),
                name="content_post_page_post_used_once",
            ),
        ]

    def __str__(self):
        return f"{self.issue_id} {self.link}"


class PostAttachment(models.TextChoices):
    NONE = "", "None"
    IMAGES = "images", "Images"
    VIDEO = "video", "Video"
    DOCUMENT = "document", "Document"
    LINK = "link", "Link"


class ContentPostDraft(ProjectBaseModel):
    """The LinkedIn post that is being written for a work item. `post_drafts.py` reads and changes it."""

    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, related_name="content_post_drafts")
    text = models.TextField(blank=True, default="")
    attachment = models.CharField(max_length=10, choices=PostAttachment.choices, blank=True, default="")
    # The files of the attachment in their order: {"asset_id", "alt_text"}. A link has at most one, its picture.
    files = models.JSONField(default=list)
    link_url = models.CharField(max_length=2000, blank=True, default="")
    link_title = models.CharField(max_length=400, blank=True, default="")
    link_description = models.TextField(blank=True, default="")
    # A fingerprint of everything above, including the content of the files. An approval holds for one version only.
    version = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        verbose_name = "Content Post Draft"
        verbose_name_plural = "Content Post Drafts"
        db_table = "content_post_drafts"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["issue"],
                condition=models.Q(deleted_at__isnull=True),
                name="content_post_draft_one_per_issue",
            )
        ]

    def __str__(self):
        return f"Post draft of {self.issue_id}"


class LinkedInConnection(ProjectBaseModel):
    """
    The sign-in of one LinkedIn account. A project has several when its pages belong to different accounts. Secrets are
    only stored encrypted, see `linkedin.py`. The row stays after disconnecting, so that its pages and posts stay too.
    """

    client_id = models.CharField(max_length=255, blank=True, default="")
    client_secret = models.TextField(blank=True, default="")
    access_token = models.TextField(blank=True, default="")
    access_expires_at = models.DateTimeField(null=True)
    refresh_token = models.TextField(blank=True, default="")
    refresh_expires_at = models.DateTimeField(null=True)
    # The page admin who connected it. Changes that Plane makes by itself are recorded in their name.
    connected_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    last_synced_at = models.DateTimeField(null=True)
    # Empty when the last check went well
    last_error = models.TextField(blank=True, default="")
    # LinkedIn allows a number of calls per UTC day
    calls_on = models.DateField(null=True)
    calls_made = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "LinkedIn Connection"
        verbose_name_plural = "LinkedIn Connections"
        db_table = "content_linkedin_connections"
        ordering = ("-created_at",)

    def __str__(self):
        return f"LinkedIn connection of {self.project_id}"


class LinkedInPage(ProjectBaseModel):
    """A company page that the connected person manages. When several of them do, it belongs to one connection."""

    connection = models.ForeignKey(LinkedInConnection, on_delete=models.CASCADE, related_name="pages")
    organization_id = models.CharField(max_length=32)
    name = models.CharField(max_length=255)
    # Whether the project posts there, and its posts are tracked
    is_active = models.BooleanField(default=False)
    # When that was first chosen. The numbers of posts that were due before are not known.
    tracked_since = models.DateTimeField(null=True)

    class Meta:
        verbose_name = "LinkedIn Page"
        verbose_name_plural = "LinkedIn Pages"
        db_table = "content_linkedin_pages"
        ordering = ("name",)
        constraints = [
            models.UniqueConstraint(
                fields=["project", "organization_id"],
                condition=models.Q(deleted_at__isnull=True),
                name="content_linkedin_page_once",
            )
        ]

    def __str__(self):
        return self.name


class LinkedInPost(ProjectBaseModel):
    """
    A post that Plane found on one of the pages, whether or not a work item belongs to it. The counts are read 24
    hours after publishing, and again after 7 days. The points of day 7 are final and never change.
    """

    page = models.ForeignKey(LinkedInPage, on_delete=models.CASCADE, related_name="posts")
    # urn:li:share:<id> or urn:li:ugcPost:<id>
    urn = models.CharField(max_length=100)
    text = models.TextField(blank=True, default="")
    published_at = models.DateTimeField()
    # {"impressions", "likes", "comments", "shares"}. Deleted after a while, the points stay.
    day1_counts = models.JSONField(null=True)
    day1_read_at = models.DateTimeField(null=True)
    day1_impression_points = models.PositiveSmallIntegerField(null=True)
    day1_engagement_points = models.PositiveSmallIntegerField(null=True)
    day7_counts = models.JSONField(null=True)
    day7_read_at = models.DateTimeField(null=True)
    day7_impression_points = models.PositiveSmallIntegerField(null=True)
    day7_engagement_points = models.PositiveSmallIntegerField(null=True)
    # How often LinkedIn answered without the numbers of a post that had some before
    missing_reads = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = "LinkedIn Post"
        verbose_name_plural = "LinkedIn Posts"
        db_table = "content_linkedin_posts"
        ordering = ("-published_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["page", "urn"],
                condition=models.Q(deleted_at__isnull=True),
                name="content_linkedin_post_once",
            )
        ]

    def __str__(self):
        return self.urn


class PublicationStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    # The files are on their way. Nothing is public yet.
    UPLOADING = "uploading", "Uploading"
    # LinkedIn was asked to publish. From here on the post may be public.
    POSTING = "posting", "Posting"
    PUBLISHED = "published", "Published"
    # Nothing became public
    FAILED = "failed", "Failed"
    # LinkedIn did not answer, so a person has to look at the page
    UNSURE = "unsure", "Unsure"


class LinkedInPublication(ProjectBaseModel):
    """One attempt to publish a work item's post from Plane. `publishing.py` moves it from status to status."""

    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, related_name="linkedin_publications")
    page = models.ForeignKey(LinkedInPage, on_delete=models.CASCADE, related_name="publications")
    writer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    post_version = models.CharField(max_length=64)
    status = models.CharField(max_length=10, choices=PublicationStatus.choices, default=PublicationStatus.QUEUED)
    error_code = models.CharField(max_length=40, blank=True, default="")
    # What LinkedIn said, in its own words
    error_message = models.TextField(blank=True, default="")
    urn = models.CharField(max_length=100, blank=True, default="")
    # When the work item was moved and connected to its post
    finished_at = models.DateTimeField(null=True)

    class Meta:
        verbose_name = "LinkedIn Publication"
        verbose_name_plural = "LinkedIn Publications"
        db_table = "content_linkedin_publications"
        ordering = ("-created_at",)
        constraints = [
            # Whatever happens, a work item is never published twice
            models.UniqueConstraint(
                fields=["issue"],
                condition=models.Q(deleted_at__isnull=True) & ~models.Q(status="failed"),
                name="content_linkedin_publication_once",
            )
        ]

    def __str__(self):
        return f"{self.issue_id} {self.status}"


class ZohoConnection(ProjectBaseModel):
    """The project's connection to Zoho CRM, for the leads. Secrets are only stored encrypted, see `zoho.py`."""

    # The Zoho region of the company, such as "com" or "in"
    region = models.CharField(max_length=10)
    client_id = models.CharField(max_length=255)
    client_secret = models.TextField(blank=True, default="")
    refresh_token = models.TextField(blank=True, default="")
    # Everything that changed in Zoho before this moment was read
    last_synced_at = models.DateTimeField(null=True)
    last_error = models.TextField(blank=True, default="")

    class Meta:
        verbose_name = "Zoho Connection"
        verbose_name_plural = "Zoho Connections"
        db_table = "content_zoho_connections"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["project"],
                condition=models.Q(deleted_at__isnull=True),
                name="content_zoho_one_per_project",
            )
        ]

    def __str__(self):
        return f"Zoho connection of {self.project_id}"


class LeadStage(models.TextChoices):
    BOOKED = "booked", "Discovery call booked"
    HELD = "held", "Discovery call held"


class ContentLead(ProjectBaseModel):
    """
    A lead that was verified in Zoho. It earns points for the person who sourced it, and keeps them whatever
    happens to it in Zoho later.
    """

    zoho_id = models.CharField(max_length=32)
    company = models.CharField(max_length=255, blank=True, default="")
    # As Zoho has it. `user` is empty while no project member matches it.
    sourced_by = models.CharField(max_length=255, blank=True, default="")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="content_leads"
    )
    stage = models.CharField(max_length=10, choices=LeadStage.choices)
    points = models.PositiveSmallIntegerField()

    class Meta:
        verbose_name = "Content Lead"
        verbose_name_plural = "Content Leads"
        db_table = "content_leads"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=["project", "zoho_id"],
                condition=models.Q(deleted_at__isnull=True),
                name="content_lead_once",
            )
        ]

    def __str__(self):
        return f"{self.zoho_id} {self.stage}"
