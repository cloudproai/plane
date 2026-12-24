# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
from collections import defaultdict

# Django imports
from django.db.models import Avg, Count, F, OuterRef, Q, Subquery, Window
from django.db.models.functions import Coalesce

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE, allow_permission
from plane.app.views.base import BaseAPIView
from plane.db.models import Issue, IssueActivity, IssueAssignee
from plane.utils.host import base_host

from .approvals import get_kept_score
from .drafts import collect_drafts
from .models import ContentReview, ReviewDecision
from .serializers import ContentReviewSerializer, ContentReviewSettingsSerializer, ContentReviewSubmitSerializer
from .services import (
    ReviewError,
    get_review_access,
    get_review_states,
    save_review_settings,
    send_for_review,
    submit_review,
)
from .states import read_review_settings


class ContentReviewBaseEndpoint(BaseAPIView):
    def handle_exception(self, exc):
        if isinstance(exc, ReviewError):
            return Response({"error": exc.message, "code": exc.code}, status=exc.status)
        return super().handle_exception(exc)

    @staticmethod
    def require_view_access(request, project_id):
        if not get_review_access(request.user, project_id).can_view:
            raise ReviewError("not_allowed", "Only reviewers and project admins can see the reviews", 403)

    def reviews(self, slug, project_id):
        return ContentReview.objects.filter(
            workspace__slug=slug, project_id=project_id, issue__deleted_at__isnull=True
        ).annotate(
            # 1 for a work item's first review, 2 for the review after its first round of changes, and so on
            round=Window(
                Count("id", filter=Q(is_check=False)), partition_by=[F("issue_id")], order_by=F("created_at").asc()
            )
        )


class ContentReviewSettingsEndpoint(ContentReviewBaseEndpoint):
    """
    How reviews work in this project: who reviews, which states are used, and what needs an approval.
    Everyone in the project may read it, only admins may change it.
    """

    # Writers need it too: it decides where the "Send for review" button shows
    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def get(self, request, slug, project_id):
        return self._settings(request, slug, project_id)

    @allow_permission([ROLE.ADMIN])
    def put(self, request, slug, project_id):
        serializer = ContentReviewSettingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        save_review_settings(slug=slug, project_id=project_id, actor=request.user, values=serializer.validated_data)
        return self._settings(request, slug, project_id)

    @staticmethod
    def _settings(request, slug, project_id):
        settings = read_review_settings(project_id)
        access = get_review_access(request.user, project_id)
        return Response(
            {
                **{step: state and state.id for step, state in settings.steps.items()},
                "is_saved": settings.is_saved,
                "min_approval_score": settings.min_approval_score,
                "approval_state_ids": [state.id for state in settings.approval_states],
                "admins_can_skip_review": settings.admins_can_skip_review,
                "reviewer_ids": access.reviewer_ids,
                # Whether the person asking may score drafts
                "can_review": access.can_review,
            },
            status=status.HTTP_200_OK,
        )


class ContentReviewQueueEndpoint(ContentReviewBaseEndpoint):
    """Work items waiting for a review, longest waiting first."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        self.require_view_access(request, project_id)
        states = get_review_states(project_id)
        sent_at = (
            IssueActivity.objects.filter(issue_id=OuterRef("pk"), field="state", new_identifier=states.in_review.id)
            .order_by("-created_at")
            .values("created_at")[:1]
        )
        issues = list(
            Issue.issue_objects.filter(workspace__slug=slug, project_id=project_id, state_id=states.in_review.id)
            .annotate(in_review_since=Coalesce(Subquery(sent_at), F("updated_at")))
            .order_by("in_review_since", "sequence_id")
            .values("id", "name", "sequence_id", "priority", "target_date", "in_review_since")
        )
        issue_ids = [issue["id"] for issue in issues]

        links = collect_drafts(issue_ids, project_id, viewer_id=request.user.id)
        writer_ids = defaultdict(list)
        for assignee in IssueAssignee.objects.filter(issue_id__in=issue_ids).order_by("created_at"):
            writer_ids[assignee.issue_id].append(assignee.assignee_id)
        past_reviews = defaultdict(list)
        for review in (
            self.reviews(slug, project_id)
            .filter(issue_id__in=issue_ids)
            .select_related("issue")
            .prefetch_related("writers", "pages")
            .order_by("-created_at")
        ):
            past_reviews[review.issue_id].append(review)

        return Response(
            [
                {
                    **issue,
                    **links[issue["id"]],
                    "writer_ids": writer_ids[issue["id"]],
                    "past_reviews": ContentReviewSerializer(past_reviews[issue["id"]], many=True).data,
                    # Set when the work was approved before, so that only its changes need a look
                    "kept_score": get_kept_score(past_reviews[issue["id"]]),
                }
                for issue in issues
            ],
            status=status.HTTP_200_OK,
        )


class ContentReviewHistoryEndpoint(ContentReviewBaseEndpoint):
    """Every review of the project, newest first."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        self.require_view_access(request, project_id)
        return self.paginate(
            request=request,
            queryset=self.reviews(slug, project_id).select_related("issue").prefetch_related("writers", "pages"),
            order_by="-created_at",
            on_results=lambda reviews: ContentReviewSerializer(reviews, many=True).data,
            default_per_page=50,
            max_per_page=100,
        )


class ContentReviewSummaryEndpoint(ContentReviewBaseEndpoint):
    """Average scores per writer, and how many reviews each reviewer has done."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def get(self, request, slug, project_id):
        self.require_view_access(request, project_id)
        reviews = ContentReview.objects.filter(
            workspace__slug=slug, project_id=project_id, issue__deleted_at__isnull=True, is_check=False
        )
        totals = {
            "reviews": Count("id"),
            "average_score": Avg("score"),
            "approved": Count("id", filter=Q(decision=ReviewDecision.APPROVED)),
            "changes_requested": Count("id", filter=Q(decision=ReviewDecision.CHANGES_REQUESTED)),
        }
        overall_rounds, writer_rounds = self._rounds_to_approval(reviews)

        writers = [
            {**row, "reviews_to_approval": self._average(writer_rounds[row["user_id"]])}
            for row in reviews.filter(writers__isnull=False)
            .order_by()
            .values(user_id=F("writers"))
            .annotate(**totals)
            .order_by("-reviews", "user_id")
        ]
        reviewers = list(
            reviews.filter(reviewer__isnull=False)
            .order_by()
            .values(user_id=F("reviewer"))
            .annotate(**totals)
            .order_by("-reviews", "user_id")
        )
        return Response(
            {
                **reviews.order_by().aggregate(**totals),
                "reviews_to_approval": self._average(overall_rounds),
                "writers": writers,
                "reviewers": reviewers,
            },
            status=status.HTTP_200_OK,
        )

    @staticmethod
    def _average(values):
        return sum(values) / len(values) if values else None

    @staticmethod
    def _rounds_to_approval(reviews):
        """How many reviews each work item took up to its first approval, overall and per writer."""
        counts, approved_issues, first_approvals = defaultdict(int), set(), {}
        for review_id, issue_id, decision in reviews.order_by("created_at").values_list("id", "issue_id", "decision"):
            if issue_id in approved_issues:
                continue
            counts[issue_id] += 1
            if decision == ReviewDecision.APPROVED:
                approved_issues.add(issue_id)
                first_approvals[review_id] = counts[issue_id]

        per_writer = defaultdict(list)
        for review_id, writer_id in ContentReview.writers.through.objects.filter(
            contentreview_id__in=first_approvals
        ).values_list("contentreview_id", "user_id"):
            per_writer[writer_id].append(first_approvals[review_id])
        return list(first_approvals.values()), per_writer


class ContentReviewSubmitEndpoint(ContentReviewBaseEndpoint):
    """Approve a draft or ask for changes."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER])
    def post(self, request, slug, project_id, pk):
        if not get_review_access(request.user, project_id).can_review:
            raise ReviewError("not_a_reviewer", "Only this project's reviewers can score drafts", 403)
        serializer = ContentReviewSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        review = submit_review(
            slug=slug,
            project_id=project_id,
            issue_id=pk,
            reviewer=request.user,
            origin=base_host(request=request, is_app=True),
            **serializer.validated_data,
        )
        review.round = ContentReview.objects.filter(
            issue=review.issue, created_at__lte=review.created_at, is_check=False
        ).count()
        return Response(
            {
                **ContentReviewSerializer(review).data,
                # Where it went, because the settings may have changed since the page was opened
                "state_name": review.issue.state.name,
            },
            status=status.HTTP_201_CREATED,
        )


class SendForReviewEndpoint(ContentReviewBaseEndpoint):
    """Let a writer hand a draft over. Allowed for whoever may change the work item's state."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER], creator=True, model=Issue)
    def post(self, request, slug, project_id, pk):
        issue = send_for_review(
            slug=slug,
            project_id=project_id,
            issue_id=pk,
            actor=request.user,
            origin=base_host(request=request, is_app=True),
        )
        return Response({"id": issue.id, "state_id": issue.state_id}, status=status.HTTP_200_OK)
