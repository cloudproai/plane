# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Third party imports
from rest_framework import serializers

# Module imports
from .linkedin_points import ENGAGEMENT_LEVELS, IMPRESSION_LEVELS
from .models import MAX_SCORE, MIN_SCORE, ContentPost, ContentReview, PostAttachment, ReviewDecision
from .post_drafts import MAX_TEXT
from .zoho import REGIONS


def _points_field(length):
    """One number per level."""
    return serializers.ListField(
        child=serializers.IntegerField(min_value=0, max_value=1000),
        required=False,
        min_length=length,
        max_length=length,
    )


class ContentReviewSubmitSerializer(serializers.Serializer):
    # Left out when only the changes in approved work were checked
    score = serializers.IntegerField(min_value=MIN_SCORE, max_value=MAX_SCORE, required=False, default=None)
    decision = serializers.ChoiceField(choices=ReviewDecision.choices)
    feedback = serializers.CharField(required=False, allow_blank=True, default="", max_length=10000)
    # The version of the LinkedIn post that the reviewer saw, empty without one
    post_version = serializers.CharField(required=False, allow_blank=True, default="", max_length=64)

    def validate(self, attrs):
        if attrs["decision"] == ReviewDecision.CHANGES_REQUESTED and not attrs["feedback"]:
            raise serializers.ValidationError({"feedback": "Write what should change"})
        return attrs


class ContentReviewSettingsSerializer(serializers.Serializer):
    in_review = serializers.UUIDField()
    ready_to_publish = serializers.UUIDField()
    changes_requested = serializers.UUIDField()
    # Whatever is left out from here on stays as it is
    # Empty: the project's admins review
    reviewer_ids = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=100)
    min_approval_score = serializers.IntegerField(min_value=MIN_SCORE, max_value=MAX_SCORE, required=False)
    # Empty: work can move anywhere without an approval
    approval_state_ids = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=100)
    admins_can_skip_review = serializers.BooleanField(required=False)
    published = serializers.UUIDField(required=False)
    # One number per score, from the lowest score to the highest
    score_points = _points_field(MAX_SCORE)
    weekly_limit = serializers.IntegerField(min_value=1, max_value=100, required=False)
    # The first number is for posts below the first level
    impression_points = _points_field(len(IMPRESSION_LEVELS) + 1)
    engagement_points = _points_field(len(ENGAGEMENT_LEVELS) + 1)
    # A booked call, and a held one
    lead_points = _points_field(2)
    # A full hour in Nepal
    refresh_hour = serializers.IntegerField(min_value=0, max_value=23, required=False)


class ContentPostSubmitSerializer(serializers.Serializer):
    """Either a pasted link, or a post that Plane found on one of the pages."""

    link = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
    page_post_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class PostFileSerializer(serializers.Serializer):
    asset_id = serializers.UUIDField()
    alt_text = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)


class PostDraftSerializer(serializers.Serializer):
    base_version = serializers.CharField(allow_blank=True, max_length=64)
    # Spaces and empty lines at the end are kept, or they would disappear while someone is typing
    text = serializers.CharField(allow_blank=True, max_length=MAX_TEXT, trim_whitespace=False)
    attachment = serializers.ChoiceField(choices=PostAttachment.choices, allow_blank=True)
    files = PostFileSerializer(many=True)
    link_url = serializers.URLField(allow_blank=True, max_length=2000)
    link_title = serializers.CharField(allow_blank=True, max_length=400, trim_whitespace=False)
    link_description = serializers.CharField(allow_blank=True, max_length=4000, trim_whitespace=False)

    def validate_link_url(self, value):
        if value and not value.lower().startswith(("http://", "https://")):
            raise serializers.ValidationError("Enter the address of a web page")
        return value


class PostUploadSerializer(serializers.Serializer):
    attachment = serializers.ChoiceField(choices=[choice for choice in PostAttachment.choices if choice[0]])
    name = serializers.CharField(max_length=255)
    type = serializers.CharField(max_length=255)
    size = serializers.IntegerField(min_value=1)


class PostLinkSerializer(serializers.Serializer):
    url = serializers.URLField(max_length=2000)


class PublishSerializer(serializers.Serializer):
    page_id = serializers.UUIDField()
    version = serializers.CharField(max_length=64)


class ResolvePublicationSerializer(serializers.Serializer):
    is_on_page = serializers.BooleanField()


class LinkedInKeysSerializer(serializers.Serializer):
    client_id = serializers.CharField(max_length=255)
    # Empty: the stored one of the same app
    client_secret = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class LinkedInSettingsSerializer(LinkedInKeysSerializer):
    client_id = serializers.CharField(max_length=255, required=False)
    active_page_ids = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=100)


class ZohoSettingsSerializer(serializers.Serializer):
    region = serializers.ChoiceField(choices=list(REGIONS))
    client_id = serializers.CharField(max_length=255)
    client_secret = serializers.CharField(max_length=1000)
    code = serializers.CharField(max_length=1000)


class AssignLeadSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()


class ContentPostSerializer(serializers.ModelSerializer):
    writer_id = serializers.UUIDField(read_only=True)
    score = serializers.IntegerField(source="review.score", read_only=True)
    # Whether Plane knows the post on the page, which it needs for the numbers
    is_connected = serializers.SerializerMethodField()

    class Meta:
        model = ContentPost
        fields = ["id", "writer_id", "link", "score", "points", "published_at", "is_connected"]
        read_only_fields = fields

    def get_is_connected(self, post):
        return post.page_post_id is not None


class ContentReviewSerializer(serializers.ModelSerializer):
    issue_id = serializers.UUIDField(read_only=True)
    issue_name = serializers.CharField(source="issue.name", read_only=True)
    issue_sequence_id = serializers.IntegerField(source="issue.sequence_id", read_only=True)
    reviewer_id = serializers.UUIDField(read_only=True)
    writer_ids = serializers.PrimaryKeyRelatedField(source="writers", many=True, read_only=True)
    page_ids = serializers.PrimaryKeyRelatedField(source="pages", many=True, read_only=True)
    round = serializers.IntegerField(read_only=True)

    class Meta:
        model = ContentReview
        fields = [
            "id",
            "issue_id",
            "issue_name",
            "issue_sequence_id",
            "reviewer_id",
            "writer_ids",
            "page_ids",
            "score",
            "is_check",
            "decision",
            "feedback",
            "round",
            "created_at",
        ]
        read_only_fields = fields
