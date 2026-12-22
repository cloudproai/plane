# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Third party imports
from rest_framework import serializers

# Module imports
from .models import MAX_SCORE, MIN_APPROVAL_SCORE, MIN_SCORE, ContentReview, ReviewDecision


class ContentReviewSubmitSerializer(serializers.Serializer):
    score = serializers.IntegerField(min_value=MIN_SCORE, max_value=MAX_SCORE)
    decision = serializers.ChoiceField(choices=ReviewDecision.choices)
    feedback = serializers.CharField(required=False, allow_blank=True, default="", max_length=10000)

    def validate(self, attrs):
        if attrs["decision"] == ReviewDecision.APPROVED and attrs["score"] < MIN_APPROVAL_SCORE:
            raise serializers.ValidationError(
                {"score": f"A draft needs a score of at least {MIN_APPROVAL_SCORE} to be approved"}
            )
        if attrs["decision"] == ReviewDecision.CHANGES_REQUESTED and not attrs["feedback"]:
            raise serializers.ValidationError({"feedback": "Write what should change"})
        return attrs


class ContentReviewSettingsSerializer(serializers.Serializer):
    in_review = serializers.UUIDField()
    ready_to_publish = serializers.UUIDField()
    changes_requested = serializers.UUIDField()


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
            "decision",
            "feedback",
            "round",
            "created_at",
        ]
        read_only_fields = fields
