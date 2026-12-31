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
from plane.app.permissions import ROLE, allow_permission, issue_hidden_from_guest, visible_issue_q
from plane.app.views.base import BaseAPIView
from plane.db.models import Issue, IssueActivity, IssueAssignee, ProjectMember
from plane.utils.host import base_host

from .approvals import get_approval, get_kept_score
from .drafts import collect_drafts
from .leaderboard import get_leaderboard, get_posts_to_link
from .linkedin import finds_posts
from .models import ContentPost, ContentPostDraft, ContentReview, ReviewDecision
from .post_drafts import describe_draft
from .posts import remove_post, save_post
from .serializers import (
    ContentPostSerializer,
    ContentPostSubmitSerializer,
    ContentReviewSerializer,
    ContentReviewSettingsSerializer,
    ContentReviewSubmitSerializer,
)
from .services import (
    ReviewError,
    get_review_access,
    get_review_states,
    save_review_settings,
    send_for_review,
    submit_review,
)
from .states import is_project_admin, read_review_settings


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
                "published": settings.published and settings.published.id,
                "score_points": settings.score_points,
                "weekly_limit": settings.weekly_limit,
                "impression_points": settings.impression_points,
                "engagement_points": settings.engagement_points,
                "lead_points": settings.lead_points,
                "refresh_hour": settings.refresh_hour,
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
        posts = {
            draft.issue_id: describe_draft(draft)
            for draft in ContentPostDraft.objects.filter(issue_id__in=issue_ids).exclude(version="")
        }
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
                    # The LinkedIn post from the editor, exactly as it would be published
                    "post": posts.get(issue["id"]),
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


class ContentPostEndpoint(ContentReviewBaseEndpoint):
    """The LinkedIn post of a work item. Whoever may move the work item may link it, only admins may remove it."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def get(self, request, slug, project_id, pk):
        if issue_hidden_from_guest(request, slug, project_id, pk):
            raise ReviewError("not_allowed", "You cannot see this work item", 403)
        return self._post(slug, project_id, pk)

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER], creator=True, model=Issue)
    def put(self, request, slug, project_id, pk):
        serializer = ContentPostSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        save_post(
            slug=slug,
            project_id=project_id,
            issue_id=pk,
            is_admin=is_project_admin(request.user, project_id),
            **serializer.validated_data,
        )
        return self._post(slug, project_id, pk)

    @allow_permission([ROLE.ADMIN])
    def delete(self, request, slug, project_id, pk):
        remove_post(slug=slug, project_id=project_id, issue_id=pk)
        return self._post(slug, project_id, pk)

    @staticmethod
    def _post(slug, project_id, issue_id):
        issue = Issue.objects.filter(pk=issue_id, project_id=project_id, workspace__slug=slug).first()
        if issue is None:
            raise ReviewError("not_found", "Work item not found", 404)
        post = ContentPost.objects.filter(issue=issue).select_related("review").first()
        return Response(
            {
                "is_approved": get_approval(issue.id) is not None,
                "finds_posts": finds_posts(project_id),
                "post": post and ContentPostSerializer(post).data,
            },
            status=status.HTTP_200_OK,
        )


class ContentLeaderboardEndpoint(ContentReviewBaseEndpoint):
    """Everyone in the project may see the leaderboard, and where the points came from."""

    @allow_permission([ROLE.ADMIN, ROLE.MEMBER, ROLE.GUEST])
    def get(self, request, slug, project_id):
        rows = get_leaderboard(project_id)
        posts_to_link = get_posts_to_link(project_id)

        # Some guests may only see the work items they created. They still see the points and the public posts.
        visible_ids = set(
            Issue.objects.filter(visible_issue_q(request.user), project_id=project_id)
            .filter(
                pk__in=[
                    *(post["issue_id"] for row in rows for post in row["posts"]),
                    *(item["issue_id"] for item in posts_to_link),
                ]
            )
            .values_list("pk", flat=True)
        )
        is_guest = not ProjectMember.objects.filter(
            project_id=project_id, member=request.user, is_active=True, role__gt=ROLE.GUEST.value
        ).exists()
        for row in rows:
            for post in row["posts"]:
                if post["issue_id"] not in visible_ids:
                    post["issue_id"] = post["issue_name"] = post["issue_sequence_id"] = None
            for lead in row["leads"] if is_guest else []:
                # Guests can be from outside the company, and the names of its leads are not public
                lead["company"] = ""
        return Response(
            {
                "rows": rows,
                "posts_to_link": [item for item in posts_to_link if item["issue_id"] in visible_ids],
            },
            status=status.HTTP_200_OK,
        )
