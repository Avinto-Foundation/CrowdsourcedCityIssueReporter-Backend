from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
import math

from .pagination import IssueMapPagination

from django.conf import settings
from django.db import models, transaction
from django.contrib.auth import get_user_model
from django.db.models import Q, Count, Avg
from django.db.models.functions import Round
from django.utils import timezone
from django.http import HttpResponse

from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.exceptions import (
    NotFound,
    ValidationError,
    PermissionDenied,
)

from .reopening import get_reopen_deadline
from .models import (
    Issue,
    IssueImage,
    IssueVote,
    IssueComment,
    IssueFlag,
    IssueSubscription,
    IssueNotification,
    IssueStatusHistory,
    IssueAssignmentHistory,
    IssuePriorityHistory,
    IssueReopenRequest,
    IssueFeedback,
)

from .serializers import (
    ALLOWED_IMAGE_CONTENT_TYPES,
    PUBLIC_COORDINATE_DECIMALS,
    IssueSerializer,
    PublicIssueSerializer,
    PublicIssueDetailSerializer,
    IssueVoteSerializer,
    get_vote_counts,
    IssueMapSerializer,
    IssueImageSerializer,
    IssueAssignmentSerializer,
    IssueCommentSerializer,
    IssueFlagSerializer,
    IssueSubscriptionSerializer,
    IssueNotificationSerializer,
    IssueStatusHistorySerializer,
    PublicIssueStatusHistorySerializer,
    InternalIssueStatusHistorySerializer,
    IssueAssignmentHistorySerializer,
    AdminIssueSerializer,
    AdminIssueFlagSerializer,
    AdminReopenRequestSerializer,
    IssueFlagReviewSerializer,
    IssueVisibilitySerializer,
    IssueCommentRemovalSerializer,
    IssuePriorityUpdateSerializer,
    IssuePriorityHistorySerializer,
    PublicIssuePriorityHistorySerializer,
    InternalIssuePriorityHistorySerializer,
    IssueReopenRequestSerializer,
    IssueFeedbackSerializer,
)

from .notifications import (
    notify_issue_submitted,
    notify_issue_assigned,
    notify_status_changed,
    notify_priority_changed,
    notify_visibility_changed,
    notify_comment_removed,
    notify_new_comment,
)

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers

from .permissions import (
    IsRegisteredUser,
    IsDistrictAdminOrSuperadmin,
    IsMunicipalityStaff,
)


def with_vote_counts(queryset):
    # Count votes in the same query instead of once per issue.
    return queryset.annotate(
        upvote_count=Count('votes', filter=Q(votes__vote_type='Up')),
        downvote_count=Count('votes', filter=Q(votes__vote_type='Down')),
    )


class IssueCreateView(generics.CreateAPIView):
    queryset = Issue.objects.all()
    serializer_class = IssueSerializer
    permission_classes = [IsRegisteredUser]

    def perform_create(self, serializer):
        issue = serializer.save(user=self.request.user)

        notify_issue_submitted(issue)


class IssueDuplicateCheckView(APIView):
    permission_classes = [IsRegisteredUser]

    @extend_schema(
        request=inline_serializer("DuplicateCheckRequest", fields={
            "category": serializers.IntegerField(),
            "latitude": serializers.FloatField(),
            "longitude": serializers.FloatField(),
        }),
        responses=OpenApiTypes.OBJECT,
        description="Find existing issues of the same category nearby.",
    )
    def post(self, request):
        category_id = request.data.get("category")
        latitude = request.data.get("latitude")
        longitude = request.data.get("longitude")

        if not category_id or latitude is None or longitude is None:
            return Response(
                {
                    "detail": "Category, latitude and longitude are required."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            latitude = float(latitude)
            longitude = float(longitude)
            category_id = int(category_id)
        except (TypeError, ValueError):
            return Response(
                {"detail": "Invalid category or coordinates."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            return Response(
                {"detail": "Invalid geographical coordinates."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        radius = getattr(settings, "ISSUE_DUPLICATE_RADIUS_METERS", 100)

        # Calculate a rough bounding box to reduce database candidates.
        latitude_delta = radius / 111320
        longitude_delta = radius / (
            111320 * max(abs(math.cos(math.radians(latitude))), 0.000001)
        )

        candidates = with_vote_counts(Issue.objects.select_related(
            'category',
            'ward__municipality__district'
        )).filter(
            is_hidden=False,
            category_id=category_id,
            latitude__gte=latitude - latitude_delta,
            latitude__lte=latitude + latitude_delta,
            longitude__gte=longitude - longitude_delta,
            longitude__lte=longitude + longitude_delta,
        )

        matches = []

        # Calculate the actual distance using the Haversine formula.
        for issue in candidates:
            issue_latitude = float(issue.latitude)
            issue_longitude = float(issue.longitude)

            lat1 = math.radians(latitude)
            lon1 = math.radians(longitude)
            lat2 = math.radians(issue_latitude)
            lon2 = math.radians(issue_longitude)

            delta_lat = lat2 - lat1
            delta_lon = lon2 - lon1

            a = (
                math.sin(delta_lat / 2) ** 2
                + math.cos(lat1)
                * math.cos(lat2)
                * math.sin(delta_lon / 2) ** 2
            )

            distance = 6371000 * 2 * math.atan2(
                math.sqrt(a),
                math.sqrt(1 - a),
            )

            if distance <= radius:
                matches.append({
                    "issue": PublicIssueSerializer(issue).data,
                    "distance_meters": round(distance, 2),
                })

        matches.sort(key=lambda item: item["distance_meters"])

        return Response({
            "radius_meters": radius,
            "count": len(matches),
            "possible_duplicates": matches,
        })


def reporting_today():
    """
    Today's date in the reporting time zone (Nepal Time).
    """
    return timezone.localdate(
        timezone=ZoneInfo(settings.REPORTING_TIME_ZONE)
    )


def reporting_day_start(day):
    """
    The moment a calendar day starts in the reporting time zone.
    """
    return datetime.combine(
        day,
        time.min,
        tzinfo=ZoneInfo(settings.REPORTING_TIME_ZONE),
    )


def filter_created_between(queryset, start_day=None, end_day=None):
    """
    Keep issues reported on or after start_day and on or before end_day,
    using Nepal Time calendar days. Either bound may be omitted.
    """
    if start_day is not None:
        queryset = queryset.filter(
            created_at__gte=reporting_day_start(start_day)
        )

    if end_day is not None:
        queryset = queryset.filter(
            created_at__lt=reporting_day_start(end_day + timedelta(days=1))
        )

    return queryset


def apply_area_and_status_filters(queryset, params):
    """
    Validate and apply the category, area and status filters shared by
    the issue list, admin lists, map and heatmap.
    """
    category_id = params.get('category')
    district_id = params.get('district')
    municipality_id = params.get('municipality')
    ward_id = params.get('ward')
    status_value = params.get('status')

    # Validate filter IDs
    filter_ids = {
        'category': category_id,
        'district': district_id,
        'municipality': municipality_id,
        'ward': ward_id,
    }

    for filter_name, filter_value in filter_ids.items():
        if filter_value is not None:
            if not filter_value.isdigit() or int(filter_value) <= 0:
                raise ValidationError(
                    f"Invalid {filter_name} ID."
                )

    # Validate issue status
    if status_value is not None:
        allowed_statuses = [
            choice[0]
            for choice in Issue._meta.get_field('status').choices
        ]

        if status_value not in allowed_statuses:
            raise ValidationError("Invalid issue status.")

    if category_id:
        queryset = queryset.filter(category_id=category_id)

    if district_id:
        queryset = queryset.filter(
            ward__municipality__district_id=district_id
        )

    if municipality_id:
        queryset = queryset.filter(
            ward__municipality_id=municipality_id
        )

    if ward_id:
        queryset = queryset.filter(ward_id=ward_id)

    if status_value:
        queryset = queryset.filter(status=status_value)

    return queryset


def apply_issue_filters(queryset, params):
    """
    Apply the shared issue list filters and sorting from query parameters.
    """
    queryset = apply_area_and_status_filters(queryset, params)

    search_query = params.get('search')
    sort_by = params.get('sort', 'newest')

    if search_query:
        queryset = queryset.filter(
            Q(title__icontains=search_query) |
            Q(description__icontains=search_query)
        )

    # Apply sorting
    if sort_by == 'oldest':
        queryset = queryset.order_by('created_at')

    elif sort_by == 'priority':
        queryset = queryset.order_by(
            models.Case(
                models.When(priority='Urgent', then=0),
                models.When(priority='High', then=1),
                models.When(priority='Medium', then=2),
                models.When(priority='Low', then=3),
            ),
            '-created_at'
        )

    elif sort_by == 'recently_updated':
        queryset = queryset.order_by('-updated_at')

    elif sort_by == 'most_upvoted':
        queryset = queryset.order_by('-upvote_count', '-created_at')

    else:
        queryset = queryset.order_by('-created_at')

    return queryset


class IssueListView(generics.ListAPIView):
    serializer_class = PublicIssueSerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        queryset = with_vote_counts(Issue.objects.filter(
            is_hidden=False
        ).select_related(
            'category',
            'ward__municipality__district'
        )).order_by('-created_at')

        return apply_issue_filters(
            queryset,
            self.request.query_params
        )


def apply_map_filters(queryset, params):
    """
    Apply the map and heatmap filters from query parameters.
    """
    queryset = apply_area_and_status_filters(queryset, params)

    # Filter by reporting date range (YYYY-MM-DD, inclusive)
    date_values = {}

    for name in ['date_from', 'date_to']:
        value = params.get(name)

        if value is None:
            continue

        try:
            date_values[name] = date.fromisoformat(value)
        except ValueError:
            raise ValidationError(f"{name} must be a date in YYYY-MM-DD format.")

    if (
        'date_from' in date_values
        and 'date_to' in date_values
        and date_values['date_from'] > date_values['date_to']
    ):
        raise ValidationError("date_from cannot be after date_to.")

    queryset = filter_created_between(
        queryset,
        date_values.get('date_from'),
        date_values.get('date_to'),
    )

    # Filter by visible map area
    bounds = ['min_lat', 'max_lat', 'min_lng', 'max_lng']

    supplied_bounds = {
        key: params.get(key)
        for key in bounds
    }

    if any(value is not None for value in supplied_bounds.values()):
        if any(value is None for value in supplied_bounds.values()):
            raise ValidationError(
                "All four map boundary parameters are required."
            )

        try:
            min_lat = float(supplied_bounds['min_lat'])
            max_lat = float(supplied_bounds['max_lat'])
            min_lng = float(supplied_bounds['min_lng'])
            max_lng = float(supplied_bounds['max_lng'])

        except (TypeError, ValueError):
            raise ValidationError(
                "Map boundary parameters must be valid numbers."
            )

        if not (
            -90 <= min_lat <= 90
            and -90 <= max_lat <= 90
            and -180 <= min_lng <= 180
            and -180 <= max_lng <= 180
            and min_lat <= max_lat
            and min_lng <= max_lng
        ):
            raise ValidationError(
                "Invalid map boundary values."
            )

        # Compare against the rounded public location, not the exact one:
        # otherwise ever smaller boxes could pin down where an issue is.
        queryset = queryset.annotate(
            public_latitude=Round(
                'latitude', precision=PUBLIC_COORDINATE_DECIMALS
            ),
            public_longitude=Round(
                'longitude', precision=PUBLIC_COORDINATE_DECIMALS
            ),
        ).filter(
            public_latitude__gte=min_lat,
            public_latitude__lte=max_lat,
            public_longitude__gte=min_lng,
            public_longitude__lte=max_lng,
        )

    return queryset


class IssueMapView(generics.ListAPIView):
    serializer_class = IssueMapSerializer
    permission_classes = [AllowAny]
    pagination_class = IssueMapPagination

    def get_queryset(self):
        queryset = Issue.objects.filter(
            is_hidden=False
        ).select_related(
            'category',
            'ward',
            'ward__municipality',
            'ward__municipality__district',
        ).order_by('-created_at')

        return apply_map_filters(
            queryset,
            self.request.query_params
        )


HEATMAP_PRECISION_DEFAULT = 2
# Never finer than the public location rounding (2 decimals, about 1 km).
HEATMAP_PRECISION_RANGE = (1, PUBLIC_COORDINATE_DECIMALS)


class IssueHeatmapView(APIView):
    """
    Public heatmap data: visible issues grouped into grid cells.

    Cells are formed by rounding coordinates to ``precision`` decimal
    places (2 by default, roughly 1.1 km), so exact locations are never
    returned.
    """
    permission_classes = [AllowAny]

    @extend_schema(
        parameters=[
            OpenApiParameter("precision", int, description="Decimal places, 1-2 (default 2)."),
            OpenApiParameter("category", int),
            OpenApiParameter("status", str),
            OpenApiParameter("district", int),
            OpenApiParameter("municipality", int),
            OpenApiParameter("ward", int),
            OpenApiParameter("date_from", OpenApiTypes.DATE),
            OpenApiParameter("date_to", OpenApiTypes.DATE),
            OpenApiParameter("min_lat", float),
            OpenApiParameter("max_lat", float),
            OpenApiParameter("min_lng", float),
            OpenApiParameter("max_lng", float),
        ],
        responses=OpenApiTypes.OBJECT,
    )
    def get(self, request):
        precision_value = request.query_params.get(
            'precision',
            str(HEATMAP_PRECISION_DEFAULT)
        )
        minimum, maximum = HEATMAP_PRECISION_RANGE

        if (
            not precision_value.isdigit()
            or not minimum <= int(precision_value) <= maximum
        ):
            raise ValidationError(
                f"precision must be a whole number from {minimum} "
                f"to {maximum}."
            )

        precision = int(precision_value)

        queryset = apply_map_filters(
            Issue.objects.filter(is_hidden=False),
            request.query_params
        )

        cells = queryset.annotate(
            cell_latitude=Round('latitude', precision=precision),
            cell_longitude=Round('longitude', precision=precision),
        ).values(
            'cell_latitude',
            'cell_longitude',
        ).annotate(
            count=Count('id')
        ).order_by('-count', 'cell_latitude', 'cell_longitude')

        points = [
            {
                'latitude': round(float(cell['cell_latitude']), precision),
                'longitude': round(float(cell['cell_longitude']), precision),
                'count': cell['count'],
            }
            for cell in cells
        ]

        return Response({
            'precision': precision,
            'total_issues': sum(point['count'] for point in points),
            'max_count': max(
                (point['count'] for point in points),
                default=0
            ),
            'points': points,
        })


class MyIssueListView(generics.ListAPIView):
    serializer_class = IssueSerializer
    permission_classes = [IsRegisteredUser]

    def get_queryset(self):
        # Reporters see their own issues with exact coordinates.
        return with_vote_counts(Issue.objects.filter(
            user=self.request.user
        ).select_related(
            'category',
            'ward__municipality__district'
        )).order_by('-created_at')


class FollowedIssueListView(generics.ListAPIView):
    serializer_class = PublicIssueSerializer
    permission_classes = [IsRegisteredUser]

    def get_queryset(self):
        # Followed issues may belong to other users, so they use the
        # public representation with approximate coordinates.
        return with_vote_counts(Issue.objects.filter(
            subscriptions__user=self.request.user,
            is_hidden=False,
        ).select_related(
            'category',
            'ward__municipality__district'
        )).order_by('-subscriptions__created_at')


class IssueDetailView(generics.RetrieveAPIView):
    queryset = with_vote_counts(Issue.objects.select_related(
        'category',
        'ward__municipality__district'
    ))
    serializer_class = PublicIssueDetailSerializer
    permission_classes = [AllowAny]

    def get_object(self):
        issue = super().get_object()
        user = self.request.user

        # Hidden issues stay visible to their reporter and the staff
        # responsible for them, and look like missing issues to others.
        if issue.is_hidden and not can_view_hidden_issue(user, issue):
            raise NotFound("No Issue matches the given query.")

        return issue


class IssueUpdateDeleteView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = IssueSerializer
    permission_classes = [IsRegisteredUser]
    http_method_names = ['get', 'put', 'patch', 'delete']

    def get_queryset(self):
        return with_vote_counts(Issue.objects.filter(
            user=self.request.user
        ).select_related(
            'category',
            'ward__municipality__district'
        ))

    def get_object(self):
        issue = super().get_object()

        if issue.status not in Issue.PRE_ASSIGNMENT_STATUSES:
            raise PermissionDenied(
                "Issues can only be edited or deleted "
                "while Submitted or Under Review."
            )

        return issue


def can_view_hidden_issue(user, issue):
    return issue.user_id == user.id or is_responsible_for_issue(user, issue)


def get_viewable_issue(pk, user):
    """
    Return the issue, treating hidden issues as missing for users who
    are neither the reporter nor responsible staff.
    """
    try:
        issue = Issue.objects.select_related(
            'ward__municipality'
        ).get(pk=pk)
    except Issue.DoesNotExist:
        raise NotFound("Issue not found.")

    if issue.is_hidden and not can_view_hidden_issue(user, issue):
        raise NotFound("Issue not found.")

    return issue


def get_issue_for_interaction(pk, user):
    """
    Return an issue that can receive new votes, comments, flags or
    subscriptions. Hidden issues accept none of these.
    """
    issue = get_viewable_issue(pk, user)

    if issue.is_hidden:
        raise ValidationError(
            {"detail": "This issue is hidden and cannot be interacted with."}
        )

    return issue


class IssueVoteView(APIView):
    permission_classes = [IsRegisteredUser]

    @extend_schema(
        request=IssueVoteSerializer,
        responses=OpenApiTypes.OBJECT,
    )
    def post(self, request, pk):
        serializer = IssueVoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vote_type = serializer.validated_data['vote_type']
        vote_name = 'upvoted' if vote_type == 'Up' else 'downvoted'

        issue = get_issue_for_interaction(pk, request.user)

        with transaction.atomic():
            vote, created = IssueVote.objects.select_for_update(
            ).get_or_create(
                issue=issue,
                user=request.user,
                defaults={'vote_type': vote_type},
            )

            if not created and vote.vote_type == vote_type:
                return Response(
                    {"detail": f"You have already {vote_name} this issue."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if not created:
                # Switching between an upvote and a downvote.
                vote.vote_type = vote_type
                vote.save(update_fields=['vote_type'])

        upvote_count, downvote_count = get_vote_counts(issue)

        return Response(
            {
                "detail": f"Issue {vote_name} successfully.",
                "vote_type": vote_type,
                "upvote_count": upvote_count,
                "downvote_count": downvote_count,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )


class IssueRemoveVoteView(APIView):
    permission_classes = [IsRegisteredUser]

    @extend_schema(request=None, responses=inline_serializer("DetailResponse", fields={"detail": serializers.CharField()}))
    def delete(self, request, pk):
        try:
            vote = IssueVote.objects.get(
                issue_id=pk,
                user=request.user
            )
        except IssueVote.DoesNotExist:
            return Response(
                {"detail": "You have not voted on this issue."},
                status=status.HTTP_404_NOT_FOUND
            )

        vote.delete()

        return Response(
            {"detail": "Vote removed successfully."},
            status=status.HTTP_200_OK
        )


class IssueCommentListCreateView(generics.ListCreateAPIView):
    serializer_class = IssueCommentSerializer

    def get_permissions(self):
        if self.request.method == 'GET':
            return [AllowAny()]
        return [IsRegisteredUser()]

    def get_queryset(self):
        issue = get_viewable_issue(self.kwargs['pk'], self.request.user)

        return IssueComment.objects.filter(
            issue=issue,
            is_removed=False,
        ).order_by('created_at')

    def perform_create(self, serializer):
        issue = get_issue_for_interaction(
            self.kwargs['pk'],
            self.request.user
        )

        comment = serializer.save(
            issue=issue,
            user=self.request.user
        )

        notify_new_comment(issue, comment)


class IssueCommentDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = IssueCommentSerializer
    permission_classes = [IsRegisteredUser]

    def get_queryset(self):
        # Authors cannot view, edit or delete a removed comment.
        return IssueComment.objects.filter(
            user=self.request.user,
            is_removed=False,
        )


class IssueCommentRemoveView(APIView):
    permission_classes = [IsDistrictAdminOrSuperadmin]

    @extend_schema(
        request=IssueCommentRemovalSerializer,
        responses=OpenApiTypes.OBJECT,
    )
    def post(self, request, pk):
        serializer = IssueCommentRemovalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            try:
                comment = IssueComment.objects.select_for_update(
                    of=('self',)
                ).select_related(
                    'issue__ward__municipality',
                    'user',
                ).get(pk=pk)
            except IssueComment.DoesNotExist:
                raise NotFound("Comment not found.")

            check_district_access(request.user, comment.issue)

            if comment.is_removed:
                raise ValidationError(
                    {"detail": "This comment has already been removed."}
                )

            comment.is_removed = True
            comment.removed_by = request.user
            comment.removed_at = timezone.now()
            comment.removal_reason = serializer.validated_data.get(
                'reason',
                ''
            )
            comment.save(update_fields=[
                'is_removed',
                'removed_by',
                'removed_at',
                'removal_reason',
            ])

            notify_comment_removed(comment, request.user)

        return Response(
            {
                "id": comment.id,
                "is_removed": True,
                "removal_reason": comment.removal_reason,
                "removed_at": comment.removed_at,
            },
            status=status.HTTP_200_OK
        )


class IssueFlagCreateView(generics.CreateAPIView):
    serializer_class = IssueFlagSerializer
    permission_classes = [IsRegisteredUser]

    def perform_create(self, serializer):
        issue = get_issue_for_interaction(
            self.kwargs['pk'],
            self.request.user
        )

        if IssueFlag.objects.filter(
            issue=issue,
            user=self.request.user
        ).exists():
            raise ValidationError(
                {"detail": "You have already flagged this issue."}
            )

        serializer.save(
            issue=issue,
            user=self.request.user
        )


class IssueSubscriptionCreateView(generics.CreateAPIView):
    serializer_class = IssueSubscriptionSerializer
    permission_classes = [IsRegisteredUser]

    def perform_create(self, serializer):
        issue = get_issue_for_interaction(
            self.kwargs['pk'],
            self.request.user
        )

        if IssueSubscription.objects.filter(
            issue=issue,
            user=self.request.user
        ).exists():
            raise ValidationError(
                {"detail": "You have already subscribed to this issue."}
            )

        serializer.save(
            issue=issue,
            user=self.request.user
        )


class IssueSubscriptionDeleteView(generics.DestroyAPIView):
    serializer_class = IssueSubscriptionSerializer
    permission_classes = [IsRegisteredUser]

    def get_object(self):
        try:
            return IssueSubscription.objects.get(
                issue_id=self.kwargs['pk'],
                user=self.request.user
            )
        except IssueSubscription.DoesNotExist:
            raise NotFound("You are not subscribed to this issue.")


class IssueNotificationListView(generics.ListAPIView):
    serializer_class = IssueNotificationSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return IssueNotification.objects.filter(
            recipient=self.request.user
        ).order_by('-created_at')


class IssueNotificationMarkAsReadView(generics.UpdateAPIView):
    serializer_class = IssueNotificationSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ['patch']

    def get_queryset(self):
        return IssueNotification.objects.filter(
            recipient=self.request.user
        )

    def perform_update(self, serializer):
        serializer.save(is_read=True)


class IssueNotificationUnreadCountView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=inline_serializer(
        "UnreadCountResponse",
        fields={"unread_count": serializers.IntegerField()},
    ))
    def get(self, request):
        unread_count = IssueNotification.objects.filter(
            recipient=request.user,
            is_read=False,
        ).count()

        return Response({"unread_count": unread_count})


class IssueNotificationMarkAllAsReadView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses=inline_serializer(
        "MarkAllReadResponse",
        fields={"marked_as_read": serializers.IntegerField()},
    ))
    def patch(self, request):
        updated_count = IssueNotification.objects.filter(
            recipient=request.user,
            is_read=False,
        ).update(is_read=True)

        return Response({"marked_as_read": updated_count})


class AssignableStaffView(APIView):
    """
    The active Municipality Staff an issue can be assigned to: those of the
    issue's municipality, fewest open assigned issues first. Only the
    administrators who can assign the issue may see the list.
    """
    permission_classes = [IsDistrictAdminOrSuperadmin]

    @extend_schema(responses=inline_serializer(
        "AssignableStaffMember",
        many=True,
        fields={
            "id": serializers.IntegerField(),
            "full_name": serializers.CharField(),
            "username": serializers.CharField(),
            "open_issue_count": serializers.IntegerField(),
        },
    ))
    def get(self, request, pk):
        try:
            issue = Issue.objects.select_related(
                'ward__municipality'
            ).get(pk=pk)
        except Issue.DoesNotExist:
            return Response(
                {"detail": "Issue not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        if (
            request.user.role.role_name == "District Admin"
            and request.user.district_id
            != issue.ward.municipality.district_id
        ):
            return Response(
                {"detail": "You cannot assign issues outside your district."},
                status=status.HTTP_403_FORBIDDEN
            )

        staff = get_user_model().objects.filter(
            is_active=True,
            role__role_name="Municipality Staff",
            municipality_id=issue.ward.municipality_id,
        ).annotate(
            open_issue_count=Count(
                'assigned_issues',
                filter=Q(assigned_issues__status__in=Issue.OPEN_STATUSES),
            )
        ).order_by('open_issue_count', 'full_name', 'id')

        return Response([
            {
                'id': member.id,
                'full_name': member.full_name,
                'username': member.username,
                'open_issue_count': member.open_issue_count,
            }
            for member in staff
        ])


class IssueAssignmentView(APIView):
    permission_classes = [IsDistrictAdminOrSuperadmin]

    @extend_schema(
        request=IssueAssignmentSerializer,
        responses=IssueAssignmentSerializer,
    )
    def patch(self, request, pk):
        with transaction.atomic():
            try:
                issue = Issue.objects.select_for_update().select_related(
                    'ward__municipality__district'
                ).get(pk=pk)
            except Issue.DoesNotExist:
                return Response(
                    {"detail": "Issue not found."},
                    status=status.HTTP_404_NOT_FOUND
                )

            role_name = request.user.role.role_name

            if role_name == "District Admin":
                issue_district_id = (
                    issue.ward.municipality.district_id
                )

                if request.user.district_id != issue_district_id:
                    return Response(
                        {
                            "detail": (
                                "You cannot assign issues outside your district."
                            )
                        },
                        status=status.HTTP_403_FORBIDDEN
                    )

            serializer = IssueAssignmentSerializer(
                issue,
                data=request.data
            )

            previous_assignee_id = issue.assigned_to_id

            serializer.is_valid(raise_exception=True)
            serializer.save()

            if issue.assigned_to_id != previous_assignee_id:
                IssueAssignmentHistory.objects.create(
                    issue=issue,
                    previous_assignee_id=previous_assignee_id,
                    new_assignee=issue.assigned_to,
                    assigned_by=request.user,
                )

                notify_issue_assigned(issue, request.user)

            if issue.status in Issue.PRE_ASSIGNMENT_STATUSES:
                previous_status = issue.status

                issue.status = 'Assigned'
                issue.save(update_fields=['status', 'updated_at'])

                IssueStatusHistory.objects.create(
                    issue=issue,
                    previous_status=previous_status,
                    new_status='Assigned',
                    changed_by=request.user,
                    remarks='Issue assigned to Municipality Staff.'
                )

                notify_status_changed(
                    issue,
                    previous_status,
                    request.user,
                )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )


class IssuePriorityUpdateView(APIView):
    permission_classes = [IsDistrictAdminOrSuperadmin]

    @extend_schema(
        request=IssuePriorityUpdateSerializer,
        responses=IssuePriorityHistorySerializer,
    )
    def patch(self, request, pk):
        serializer = IssuePriorityUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        new_priority = serializer.validated_data['priority']
        remarks = serializer.validated_data.get('remarks', '')

        with transaction.atomic():
            try:
                issue = Issue.objects.select_for_update().select_related(
                    'ward__municipality'
                ).get(pk=pk)
            except Issue.DoesNotExist:
                return Response(
                    {"detail": "Issue not found."},
                    status=status.HTTP_404_NOT_FOUND
                )

            if (
                request.user.role.role_name == "District Admin"
                and request.user.district_id
                != issue.ward.municipality.district_id
            ):
                return Response(
                    {
                        "detail": (
                            "You cannot change the priority of issues "
                            "outside your district."
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            if issue.status in Issue.RESOLVED_STATUSES:
                return Response(
                    {
                        "detail": (
                            "Priority cannot be changed for resolved "
                            "or closed issues."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if issue.priority == new_priority:
                return Response(
                    {
                        "priority": (
                            f"The issue priority is already {new_priority}."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            previous_priority = issue.priority

            issue.priority = new_priority
            issue.save(update_fields=['priority', 'updated_at'])

            history = IssuePriorityHistory.objects.create(
                issue=issue,
                previous_priority=previous_priority,
                new_priority=new_priority,
                changed_by=request.user,
                remarks=remarks,
            )

            notify_priority_changed(issue, previous_priority, request.user)

        return Response(
            IssuePriorityHistorySerializer(history).data,
            status=status.HTTP_200_OK
        )


def is_responsible_for_issue(user, issue):
    """
    Return True for Superadmins, District Admins of the issue's district
    and Municipality Staff of the issue's municipality.
    """
    if not user.is_authenticated or user.role is None:
        return False

    role_name = user.role.role_name

    if role_name == 'Superadmin':
        return True

    if role_name == 'District Admin':
        return user.district_id == issue.ward.municipality.district_id

    if role_name == 'Municipality Staff':
        return user.municipality_id == issue.ward.municipality_id

    return False


def get_admin_issue_queryset():
    return with_vote_counts(Issue.objects.select_related(
        'category',
        'ward__municipality__district',
        'user',
        'assigned_to__role',
    )).order_by('-created_at')


def apply_admin_issue_filters(queryset, params):
    """
    Apply filters only available to staff and administrators.
    """
    assigned_to = params.get('assigned_to')
    unassigned = params.get('unassigned')
    priority = params.get('priority')
    inactive_days = params.get('inactive_days')
    hidden = params.get('hidden')
    flagged = params.get('flagged')

    for name, value in [('hidden', hidden), ('flagged', flagged)]:
        if value is not None and value not in ['true', 'false']:
            raise ValidationError(f"{name} must be true or false.")

    if hidden is not None:
        queryset = queryset.filter(is_hidden=(hidden == 'true'))

    if flagged is not None:
        pending_flags = IssueFlag.objects.filter(
            issue=models.OuterRef('pk'),
            status='Pending',
        )

        if flagged == 'true':
            queryset = queryset.filter(models.Exists(pending_flags))
        else:
            queryset = queryset.exclude(models.Exists(pending_flags))

    if assigned_to is not None:
        if not assigned_to.isdigit() or int(assigned_to) <= 0:
            raise ValidationError("Invalid assigned_to ID.")

        queryset = queryset.filter(assigned_to_id=assigned_to)

    if unassigned is not None:
        if unassigned not in ['true', 'false']:
            raise ValidationError("unassigned must be true or false.")

        queryset = queryset.filter(
            assigned_to__isnull=(unassigned == 'true')
        )

    if priority is not None:
        allowed_priorities = [choice[0] for choice in Issue.PRIORITY_CHOICES]

        if priority not in allowed_priorities:
            raise ValidationError("Invalid issue priority.")

        queryset = queryset.filter(priority=priority)

    if inactive_days is not None:
        if not inactive_days.isdigit() or int(inactive_days) <= 0:
            raise ValidationError(
                "inactive_days must be a positive whole number."
            )

        # Open issues that have not been updated recently.
        cutoff = timezone.now() - timedelta(days=int(inactive_days))
        queryset = queryset.filter(
            status__in=Issue.OPEN_STATUSES,
            updated_at__lt=cutoff,
        )

    return queryset


class AdminIssueListView(generics.ListAPIView):
    serializer_class = AdminIssueSerializer
    permission_classes = [IsDistrictAdminOrSuperadmin]

    def get_queryset(self):
        queryset = get_admin_issue_queryset()
        user = self.request.user

        if user.role.role_name == 'District Admin':
            queryset = queryset.filter(
                ward__municipality__district_id=user.district_id
            )

        queryset = apply_admin_issue_filters(
            queryset,
            self.request.query_params
        )

        return apply_issue_filters(queryset, self.request.query_params)


class AdminIssueDetailView(generics.RetrieveAPIView):
    serializer_class = AdminIssueSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return get_admin_issue_queryset()

    def get_object(self):
        issue = super().get_object()

        if not is_responsible_for_issue(self.request.user, issue):
            raise PermissionDenied(
                "You do not have permission to view this issue's "
                "full details."
            )

        return issue


class StaffAssignedIssueListView(generics.ListAPIView):
    serializer_class = AdminIssueSerializer
    permission_classes = [IsMunicipalityStaff]

    def get_queryset(self):
        queryset = get_admin_issue_queryset().filter(
            assigned_to=self.request.user
        )

        return apply_issue_filters(queryset, self.request.query_params)


def check_district_access(user, issue):
    """
    District Admins may only moderate issues in their own district.
    """
    if (
        user.role.role_name == 'District Admin'
        and user.district_id != issue.ward.municipality.district_id
    ):
        raise PermissionDenied(
            "You cannot moderate issues outside your district."
        )


class AdminIssueFlagListView(generics.ListAPIView):
    serializer_class = AdminIssueFlagSerializer
    permission_classes = [IsDistrictAdminOrSuperadmin]

    def get_queryset(self):
        queryset = IssueFlag.objects.select_related(
            'issue',
            'user__role',
            'reviewed_by__role',
        ).order_by('-created_at')

        user = self.request.user

        if user.role.role_name == 'District Admin':
            queryset = queryset.filter(
                issue__ward__municipality__district_id=user.district_id
            )

        status_value = self.request.query_params.get('status')
        reason = self.request.query_params.get('reason')

        if status_value is not None:
            allowed_statuses = [
                choice[0] for choice in IssueFlag.STATUS_CHOICES
            ]

            if status_value not in allowed_statuses:
                raise ValidationError("Invalid flag status.")

            queryset = queryset.filter(status=status_value)

        if reason is not None:
            allowed_reasons = [
                choice[0] for choice in IssueFlag.REASON_CHOICES
            ]

            if reason not in allowed_reasons:
                raise ValidationError("Invalid flag reason.")

            queryset = queryset.filter(reason=reason)

        return queryset


class AdminReopenRequestListView(generics.ListAPIView):
    """
    List reopening requests for review: District Admins see their own
    district, Superadmins see every request. Filter with ?status=Pending
    and ?issue=<id>.
    """
    serializer_class = AdminReopenRequestSerializer
    permission_classes = [IsDistrictAdminOrSuperadmin]

    @extend_schema(
        parameters=[
            OpenApiParameter(
                "status",
                OpenApiTypes.STR,
                enum=[
                    choice[0]
                    for choice in IssueReopenRequest.STATUS_CHOICES
                ],
            ),
            OpenApiParameter("issue", OpenApiTypes.INT),
        ],
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        queryset = IssueReopenRequest.objects.select_related(
            'issue',
            'user__role',
            'reviewed_by__role',
        ).order_by('-created_at')

        user = self.request.user

        if user.role.role_name == 'District Admin':
            queryset = queryset.filter(
                issue__ward__municipality__district_id=user.district_id
            )

        issue_value = self.request.query_params.get('issue')

        if issue_value is not None:
            if not issue_value.isdigit():
                raise ValidationError("issue must be an issue id.")

            queryset = queryset.filter(issue_id=int(issue_value))

        status_value = self.request.query_params.get('status')

        if status_value is not None:
            allowed_statuses = [
                choice[0] for choice in IssueReopenRequest.STATUS_CHOICES
            ]

            if status_value not in allowed_statuses:
                raise ValidationError("Invalid reopening request status.")

            queryset = queryset.filter(status=status_value)

        return queryset


class IssueFlagReviewView(APIView):
    permission_classes = [IsDistrictAdminOrSuperadmin]

    @extend_schema(
        request=IssueFlagReviewSerializer,
        responses=AdminIssueFlagSerializer,
    )
    def patch(self, request, pk):
        serializer = IssueFlagReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        new_status = serializer.validated_data['status']
        hide_issue = serializer.validated_data['hide_issue']
        notes = serializer.validated_data.get('notes', '')

        with transaction.atomic():
            try:
                flag = IssueFlag.objects.select_for_update().select_related(
                    'issue__ward__municipality'
                ).get(pk=pk)
            except IssueFlag.DoesNotExist:
                raise NotFound("Flag not found.")

            issue = flag.issue
            check_district_access(request.user, issue)

            if flag.status != 'Pending':
                raise ValidationError(
                    {"detail": "This flag has already been reviewed."}
                )

            reviewed_at = timezone.now()

            flag.status = new_status
            flag.reviewed_by = request.user
            flag.reviewed_at = reviewed_at
            flag.review_notes = notes
            flag.save(update_fields=[
                'status',
                'reviewed_by',
                'reviewed_at',
                'review_notes',
            ])

            if hide_issue and not issue.is_hidden:
                issue.is_hidden = True
                issue.save(update_fields=['is_hidden', 'updated_at'])

                # Hiding the issue settles every other pending flag on it.
                IssueFlag.objects.filter(
                    issue=issue,
                    status='Pending',
                ).update(
                    status='Reviewed',
                    reviewed_by=request.user,
                    reviewed_at=reviewed_at,
                    review_notes=notes,
                )

                notify_visibility_changed(issue, request.user)

        return Response(
            AdminIssueFlagSerializer(flag).data,
            status=status.HTTP_200_OK
        )


class IssueVisibilityView(APIView):
    permission_classes = [IsDistrictAdminOrSuperadmin]

    @extend_schema(
        request=IssueVisibilitySerializer,
        responses=inline_serializer("VisibilityResponse", fields={
            "id": serializers.IntegerField(),
            "is_hidden": serializers.BooleanField(),
        }),
    )
    def patch(self, request, pk):
        serializer = IssueVisibilitySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        is_hidden = serializer.validated_data['is_hidden']

        with transaction.atomic():
            try:
                issue = Issue.objects.select_for_update().select_related(
                    'ward__municipality'
                ).get(pk=pk)
            except Issue.DoesNotExist:
                raise NotFound("Issue not found.")

            check_district_access(request.user, issue)

            if issue.is_hidden == is_hidden:
                state = 'hidden' if is_hidden else 'visible'
                raise ValidationError(
                    {"is_hidden": f"The issue is already {state}."}
                )

            issue.is_hidden = is_hidden
            issue.save(update_fields=['is_hidden', 'updated_at'])

            notify_visibility_changed(issue, request.user)

        return Response(
            {"id": issue.id, "is_hidden": issue.is_hidden},
            status=status.HTTP_200_OK
        )


class IssueStatusHistoryView(generics.ListAPIView):
    """
    Public status timeline, oldest first. Hidden issues are only visible
    to the reporter and responsible staff.
    """
    permission_classes = [AllowAny]
    pagination_class = None

    def get_issue(self):
        if not hasattr(self, '_issue'):
            self._issue = get_viewable_issue(
                self.kwargs['pk'],
                self.request.user,
            )

        return self._issue

    def get_serializer_class(self):
        if getattr(self, 'swagger_fake_view', False):
            return PublicIssueStatusHistorySerializer

        # Everyone can follow an issue's progress, but who made each
        # change and internal remarks are only shown to responsible staff.
        if is_responsible_for_issue(self.request.user, self.get_issue()):
            return InternalIssueStatusHistorySerializer

        return PublicIssueStatusHistorySerializer

    def get_queryset(self):
        return IssueStatusHistory.objects.filter(
            issue=self.get_issue()
        ).select_related('changed_by__role').order_by('created_at', 'id')


class IssuePriorityHistoryView(generics.ListAPIView):
    """
    Public priority timeline, oldest first. Responsible staff and admins
    also see who made each change and the remarks. Hidden issues are only
    visible to the reporter and responsible staff.
    """
    permission_classes = [AllowAny]
    pagination_class = None

    def get_issue(self):
        if not hasattr(self, '_issue'):
            self._issue = get_viewable_issue(
                self.kwargs['pk'],
                self.request.user,
            )

        return self._issue

    def get_serializer_class(self):
        if getattr(self, 'swagger_fake_view', False):
            return PublicIssuePriorityHistorySerializer

        if is_responsible_for_issue(self.request.user, self.get_issue()):
            return InternalIssuePriorityHistorySerializer

        return PublicIssuePriorityHistorySerializer

    def get_queryset(self):
        return IssuePriorityHistory.objects.filter(
            issue=self.get_issue()
        ).select_related('changed_by__role').order_by('created_at', 'id')


class IssueAssignmentHistoryView(generics.ListAPIView):
    serializer_class = IssueAssignmentHistorySerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def get_issue(self):
        try:
            return Issue.objects.select_related(
                'ward__municipality'
            ).get(pk=self.kwargs['pk'])
        except Issue.DoesNotExist:
            raise NotFound("Issue not found.")

    def check_issue_access(self, issue):
        # Staff identities are not public, so only administrators and
        # staff responsible for the issue's area can view assignments.
        if is_responsible_for_issue(self.request.user, issue):
            return

        raise PermissionDenied(
            "You do not have permission to view this issue's "
            "assignment history."
        )

    def get_queryset(self):
        issue = self.get_issue()
        self.check_issue_access(issue)

        return IssueAssignmentHistory.objects.filter(
            issue=issue
        ).select_related(
            'previous_assignee__role',
            'new_assignee__role',
            'assigned_by__role',
        ).order_by('created_at', 'id')


class IssueStatusUpdateView(APIView):
    permission_classes = [IsMunicipalityStaff]

    ALLOWED_TRANSITIONS = {
        'Assigned': ['In Progress'],
        'In Progress': ['Resolved'],
    }

    @extend_schema(
        request=inline_serializer("StaffStatusUpdateRequest", fields={
            "status": serializers.ChoiceField(choices=["In Progress", "Resolved"]),
            "remarks": serializers.CharField(required=False),
        }),
        responses=IssueStatusHistorySerializer,
    )
    def patch(self, request, pk):
        with transaction.atomic():
            try:
                issue = Issue.objects.select_for_update().get(pk=pk)
            except Issue.DoesNotExist:
                return Response(
                    {"detail": "Issue not found."},
                    status=status.HTTP_404_NOT_FOUND
                )

            if issue.assigned_to_id != request.user.id:
                return Response(
                    {
                        "detail": (
                            "You can only update issues assigned to you."
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            new_status = request.data.get('status')
            remarks = request.data.get('remarks', '')

            valid_statuses = [
                choice[0] for choice in Issue.STATUS_CHOICES
            ]

            if new_status not in valid_statuses:
                return Response(
                    {"status": "Please provide a valid issue status."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            allowed_statuses = self.ALLOWED_TRANSITIONS.get(
                issue.status, []
            )

            if new_status not in allowed_statuses:
                return Response(
                    {
                        "detail": (
                            f"Status cannot change from {issue.status} "
                            f"to {new_status}."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            previous_status = issue.status

            issue.status = new_status
            issue.save(update_fields=['status', 'updated_at'])

            history = IssueStatusHistory.objects.create(
                issue=issue,
                previous_status=previous_status,
                new_status=new_status,
                changed_by=request.user,
                remarks=remarks
            )

            notify_status_changed(
                issue,
                previous_status,
                request.user,
            )

        return Response(
            IssueStatusHistorySerializer(history).data,
            status=status.HTTP_200_OK
        )


class IssueAdminStatusUpdateView(APIView):
    permission_classes = [IsDistrictAdminOrSuperadmin]

    ALLOWED_TRANSITIONS = {
        'Submitted': ['Under Review'],
        'Resolved': ['Closed'],
    }

    @extend_schema(
        request=inline_serializer("AdminStatusUpdateRequest", fields={
            "status": serializers.ChoiceField(choices=["Under Review", "Closed"]),
            "remarks": serializers.CharField(required=False),
        }),
        responses=IssueStatusHistorySerializer,
    )
    def patch(self, request, pk):
        new_status = request.data.get('status')
        remarks = request.data.get('remarks', '')

        with transaction.atomic():
            try:
                issue = Issue.objects.select_for_update().select_related(
                    'ward__municipality'
                ).get(pk=pk)
            except Issue.DoesNotExist:
                return Response(
                    {"detail": "Issue not found."},
                    status=status.HTTP_404_NOT_FOUND
                )

            if (
                request.user.role.role_name == "District Admin"
                and request.user.district_id
                != issue.ward.municipality.district_id
            ):
                return Response(
                    {
                        "detail": (
                            "You cannot update issues outside your district."
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            allowed_statuses = self.ALLOWED_TRANSITIONS.get(
                issue.status, []
            )

            if new_status not in allowed_statuses:
                return Response(
                    {
                        "detail": (
                            f"Status cannot change from {issue.status} "
                            f"to {new_status}."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if new_status == 'Closed':
                error = self.get_closing_error(issue)

                if error:
                    return Response(
                        {"detail": error},
                        status=status.HTTP_400_BAD_REQUEST
                    )

            previous_status = issue.status

            issue.status = new_status
            issue.save(update_fields=['status', 'updated_at'])

            history = IssueStatusHistory.objects.create(
                issue=issue,
                previous_status=previous_status,
                new_status=new_status,
                changed_by=request.user,
                remarks=remarks
            )

            notify_status_changed(
                issue,
                previous_status,
                request.user,
            )

        return Response(
            IssueStatusHistorySerializer(history).data,
            status=status.HTTP_200_OK
        )

    def get_closing_error(self, issue):
        # An issue can only be closed once the reporter can no longer
        # request reopening.
        if IssueReopenRequest.objects.filter(
            issue=issue,
            status='Pending'
        ).exists():
            return (
                "This issue has a pending reopening request and "
                "cannot be closed yet."
            )

        reopen_deadline = get_reopen_deadline(issue)

        if reopen_deadline is None:
            return None

        if timezone.now() <= reopen_deadline:
            return (
                "This issue can be closed after the 7-day reopening "
                "period ends."
            )

        return None


class IssueReopenRequestCreateView(APIView):
    permission_classes = [IsRegisteredUser]

    @extend_schema(
        request=IssueReopenRequestSerializer,
        responses=IssueReopenRequestSerializer,
    )
    def post(self, request, pk):
        with transaction.atomic():
            try:
                issue = Issue.objects.select_for_update().get(pk=pk)
            except Issue.DoesNotExist:
                return Response(
                    {"detail": "Issue not found."},
                    status=status.HTTP_404_NOT_FOUND
                )

            if issue.user_id != request.user.id:
                return Response(
                    {
                        "detail": (
                            "Only the original reporter can request reopening."
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            if issue.status != 'Resolved':
                return Response(
                    {
                        "detail": (
                            "Only resolved issues can be reopened."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            deadline = get_reopen_deadline(issue)

            if deadline is None:
                return Response(
                    {
                        "detail": (
                            "The resolution date could not be determined."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if timezone.now() > deadline:
                return Response(
                    {
                        "detail": (
                            "Reopening requests must be submitted within "
                            "7 days of resolution."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if IssueReopenRequest.objects.filter(
                issue=issue,
                status='Pending'
            ).exists():
                return Response(
                    {
                        "detail": (
                            "A reopening request is already pending."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            serializer = IssueReopenRequestSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)

            reopen_request = serializer.save(
                issue=issue,
                user=request.user
            )

        return Response(
            IssueReopenRequestSerializer(reopen_request).data,
            status=status.HTTP_201_CREATED
        )


class IssueReopenRequestReviewView(APIView):
    permission_classes = [IsDistrictAdminOrSuperadmin]

    @extend_schema(
        request=inline_serializer("ReopenReviewRequest", fields={
            "status": serializers.ChoiceField(choices=["Approved", "Rejected"]),
            "review_remarks": serializers.CharField(required=False),
        }),
        responses=IssueReopenRequestSerializer,
    )
    def patch(self, request, pk):
        decision = request.data.get('status')
        review_remarks = request.data.get('review_remarks', '')

        if decision not in ['Approved', 'Rejected']:
            return Response(
                {
                    "detail": (
                        "Status must be either Approved or Rejected."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        with transaction.atomic():
            try:
                reopen_request = (
                    IssueReopenRequest.objects.select_for_update()
                    .select_related(
                        'issue__ward__municipality__district',
                        'user'
                    )
                    .get(pk=pk)
                )
            except IssueReopenRequest.DoesNotExist:
                return Response(
                    {"detail": "Reopening request not found."},
                    status=status.HTTP_404_NOT_FOUND
                )

            issue = reopen_request.issue
            role_name = request.user.role.role_name

            if role_name == "District Admin":
                issue_district_id = (
                    issue.ward.municipality.district_id
                )

                if request.user.district_id != issue_district_id:
                    return Response(
                        {
                            "detail": (
                                "You cannot review requests outside your district."
                            )
                        },
                        status=status.HTTP_403_FORBIDDEN
                    )

            if reopen_request.status != 'Pending':
                return Response(
                    {
                        "detail": (
                            "This reopening request has already been reviewed."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if issue.status != 'Resolved':
                return Response(
                    {
                        "detail": (
                            "This issue is no longer in the Resolved status."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            reopen_request.status = decision
            reopen_request.reviewed_by = request.user
            reopen_request.review_remarks = review_remarks
            reopen_request.reviewed_at = timezone.now()
            reopen_request.save(
                update_fields=[
                    'status',
                    'reviewed_by',
                    'review_remarks',
                    'reviewed_at',
                ]
            )

            if decision == 'Approved':
                previous_status = issue.status
                issue.status = 'Under Review'
                issue.save(update_fields=['status', 'updated_at'])

                IssueStatusHistory.objects.create(
                    issue=issue,
                    previous_status=previous_status,
                    new_status='Under Review',
                    changed_by=request.user,
                    remarks=f"Issue reopened. {review_remarks}".strip()
                )

                # The requester receives the decision notification below.
                notify_status_changed(
                    issue,
                    previous_status,
                    request.user,
                    exclude=[reopen_request.user],
                )

            else:
                IssueStatusHistory.objects.create(
                    issue=issue,
                    previous_status=issue.status,
                    new_status=issue.status,
                    changed_by=request.user,
                    entry_type=IssueStatusHistory.REOPEN_REJECTED,
                    remarks=(
                        f"Reopening request rejected. {review_remarks}"
                    ).strip()
                )

            IssueNotification.objects.create(
                issue=issue,
                recipient=reopen_request.user,
                message=(
                    f"Your reopening request for issue #{issue.id} "
                    f"has been {decision.lower()}."
                )
            )

        return Response(
            IssueReopenRequestSerializer(reopen_request).data,
            status=status.HTTP_200_OK
        )


class IssueFeedbackCreateView(generics.CreateAPIView):
    serializer_class = IssueFeedbackSerializer
    permission_classes = [IsRegisteredUser]

    def perform_create(self, serializer):
        try:
            issue = Issue.objects.get(pk=self.kwargs['pk'])
        except Issue.DoesNotExist:
            raise NotFound("Issue not found.")

        if issue.user_id != self.request.user.id:
            raise ValidationError(
                {
                    "detail": (
                        "Only the original reporter can submit feedback."
                    )
                }
            )

        if issue.status not in Issue.RESOLVED_STATUSES:
            raise ValidationError(
                {
                    "detail": (
                        "Feedback can only be submitted for resolved issues."
                    )
                }
            )

        if IssueFeedback.objects.filter(
            issue=issue,
            user=self.request.user
        ).exists():
            raise ValidationError(
                {
                    "detail": (
                        "You have already submitted feedback for this issue."
                    )
                }
            )

        serializer.save(
            issue=issue,
            user=self.request.user
        )


LONGEST_WAITING_LIMIT = 5
MOST_AFFECTED_LIMIT = 5


def build_most_affected_areas(issues):
    """
    Wards and municipalities with the most issues, ranked by total issues,
    then open issues, then name.
    """
    counts = {
        'total_issues': Count('id'),
        'open_issues': Count(
            'id',
            filter=models.Q(status__in=Issue.OPEN_STATUSES),
        ),
    }

    wards = (
        issues.values(
            'ward_id',
            'ward__ward_number',
            'ward__municipality__municipality_name',
            'ward__municipality__district__district_name',
        )
        .annotate(**counts)
        .order_by(
            '-total_issues',
            '-open_issues',
            'ward__municipality__municipality_name',
            'ward__ward_number',
        )[:MOST_AFFECTED_LIMIT]
    )

    municipalities = (
        issues.values(
            'ward__municipality_id',
            'ward__municipality__municipality_name',
            'ward__municipality__district__district_name',
        )
        .annotate(**counts)
        .order_by(
            '-total_issues',
            '-open_issues',
            'ward__municipality__municipality_name',
        )[:MOST_AFFECTED_LIMIT]
    )

    return {
        'wards': [
            {
                'ward_id': row['ward_id'],
                'ward_number': row['ward__ward_number'],
                'municipality_name': (
                    row['ward__municipality__municipality_name']
                ),
                'district_name': (
                    row['ward__municipality__district__district_name']
                ),
                'total_issues': row['total_issues'],
                'open_issues': row['open_issues'],
            }
            for row in wards
        ],
        'municipalities': [
            {
                'municipality_id': row['ward__municipality_id'],
                'municipality_name': (
                    row['ward__municipality__municipality_name']
                ),
                'district_name': (
                    row['ward__municipality__district__district_name']
                ),
                'total_issues': row['total_issues'],
                'open_issues': row['open_issues'],
            }
            for row in municipalities
        ],
    }


def duration_to_hours(duration):
    if duration is None:
        return None

    return round(duration.total_seconds() / 3600, 1)


def build_resolution_stats(issues):
    """
    Resolution statistics for a dashboard's issues.

    Resolution time runs from when the issue was reported to its most
    recent change to Resolved. Resolved issues without a status history
    record still count towards the resolution rate but not the times.
    """
    latest_resolution = IssueStatusHistory.objects.filter(
        issue=models.OuterRef('pk'),
        new_status='Resolved',
        entry_type=IssueStatusHistory.STATUS_CHANGE,
    ).order_by('-created_at').values('created_at')[:1]

    timed_issues = issues.filter(
        status__in=Issue.RESOLVED_STATUSES
    ).annotate(
        resolved_at=models.Subquery(latest_resolution)
    ).exclude(
        resolved_at=None
    ).annotate(
        resolution_time=models.ExpressionWrapper(
            models.F('resolved_at') - models.F('created_at'),
            output_field=models.DurationField(),
        )
    )

    resolved_filter = Q(status__in=Issue.RESOLVED_STATUSES)

    totals = issues.aggregate(
        total=Count('id'),
        resolved=Count('id', filter=resolved_filter),
    )

    time_totals = timed_issues.aggregate(
        average=Avg('resolution_time'),
        fastest=models.Min('resolution_time'),
        slowest=models.Max('resolution_time'),
    )

    open_issues = issues.exclude(status__in=Issue.RESOLVED_STATUSES)
    now = timezone.now()

    def breakdown(id_field, name_fields, order_field=None):
        extra = [order_field] if order_field else []
        groups = {
            row[id_field]: row
            for row in issues.values(id_field, *name_fields, *extra).annotate(
                total=Count('id'),
                resolved=Count('id', filter=resolved_filter),
            )
        }

        average_times = {
            row[id_field]: row['average']
            for row in timed_issues.values(id_field).annotate(
                average=Avg('resolution_time')
            )
        }

        results = []

        for group_id, row in groups.items():
            results.append({
                'id': group_id,
                **{name: row[name] for name in name_fields},
                'total_issues': row['total'],
                'resolved_issues': row['resolved'],
                'resolution_rate': round(
                    row['resolved'] / row['total'] * 100, 1
                ),
                'average_resolution_hours': duration_to_hours(
                    average_times.get(group_id)
                ),
            })

        def sort_key(item):
            order = groups[item['id']][order_field] if order_field else 0
            return (order or 0, item[name_fields[0]] or '')

        return sorted(results, key=sort_key)

    longest_waiting = [
        {
            'id': issue.id,
            'title': issue.title,
            'status': issue.status,
            'priority': issue.priority,
            'days_open': (now - issue.created_at).days,
        }
        for issue in open_issues.order_by('created_at')[
            :LONGEST_WAITING_LIMIT
        ]
    ]

    return {
        'resolved_issues': totals['resolved'],
        'open_issues': totals['total'] - totals['resolved'],
        'resolution_rate': (
            round(totals['resolved'] / totals['total'] * 100, 1)
            if totals['total'] else None
        ),
        'timed_resolutions': timed_issues.count(),
        'average_resolution_hours': duration_to_hours(time_totals['average']),
        'fastest_resolution_hours': duration_to_hours(time_totals['fastest']),
        'slowest_resolution_hours': duration_to_hours(time_totals['slowest']),
        'open_over_7_days': open_issues.filter(
            created_at__lt=now - timedelta(days=7)
        ).count(),
        'open_over_30_days': open_issues.filter(
            created_at__lt=now - timedelta(days=30)
        ).count(),
        'longest_waiting': longest_waiting,
        'by_category': breakdown(
            'category_id',
            ['category__category_name_en', 'category__category_name_ne'],
            order_field='category__display_order',
        ),
        'by_municipality': breakdown(
            'ward__municipality_id',
            ['ward__municipality__municipality_name'],
        ),
    }


class IssueDashboardView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        parameters=[
            OpenApiParameter("period", str, enum=["all", "week", "month", "custom"]),
            OpenApiParameter("start_date", OpenApiTypes.DATE),
            OpenApiParameter("end_date", OpenApiTypes.DATE),
        ],
        responses=OpenApiTypes.OBJECT,
    )
    def get(self, request):
        user = request.user
        role_name = user.role.role_name if user.role else None

        issues = Issue.objects.select_related(
            "category",
            "ward__municipality__district"
        ).all()

        if role_name == "District Admin":
            if not user.district:
                return Response(
                    {"detail": "No district assigned to this account."},
                    status=status.HTTP_403_FORBIDDEN
                )
            issues = issues.filter(
                ward__municipality__district=user.district
            )

        elif role_name == "Municipality Staff":
            if not user.municipality:
                return Response(
                    {"detail": "No municipality assigned to this account."},
                    status=status.HTTP_403_FORBIDDEN
                )
            issues = issues.filter(
                ward__municipality=user.municipality
            )

        elif role_name != "Superadmin":
            return Response(
                {"detail": "You do not have permission to access this dashboard."},
                status=status.HTTP_403_FORBIDDEN
            )

        period = request.query_params.get("period", "all")
        today = reporting_today()

        if period == "week":
            start_date = today - timedelta(days=today.weekday())
            issues = filter_created_between(issues, start_date)

        elif period == "month":
            start_date = today.replace(day=1)
            issues = filter_created_between(issues, start_date)

        elif period == "custom":
            start_value = request.query_params.get("start_date")
            end_value = request.query_params.get("end_date")

            if not start_value or not end_value:
                return Response(
                    {"detail": "Both start_date and end_date are required."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                start_date = date.fromisoformat(start_value)
                end_date = date.fromisoformat(end_value)
            except ValueError:
                return Response(
                    {"detail": "Dates must use YYYY-MM-DD format."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if start_date > end_date:
                return Response(
                    {"detail": "start_date cannot be after end_date."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            issues = filter_created_between(issues, start_date, end_date)

        elif period != "all":
            return Response(
                {"detail": "Invalid period. Use all, week, month, or custom."},
                status=status.HTTP_400_BAD_REQUEST
            )

        total_issues = issues.count()

        status_counts = {
            choice[0]: 0 for choice in Issue.STATUS_CHOICES
        }
        for item in issues.values("status").annotate(count=Count("id")):
            status_counts[item["status"]] = item["count"]

        priority_counts = {
            choice[0]: 0 for choice in Issue.PRIORITY_CHOICES
        }
        for item in issues.values("priority").annotate(count=Count("id")):
            priority_counts[item["priority"]] = item["count"]

        category_counts = list(
            issues.values("category__category_name_en")
            .annotate(count=Count("id"))
            .order_by("category__category_name_en")
        )

        district_counts = list(
            issues.values("ward__municipality__district__district_name")
            .annotate(count=Count("id"))
            .order_by("ward__municipality__district__district_name")
        )

        municipality_counts = list(
            issues.values("ward__municipality__municipality_name")
            .annotate(count=Count("id"))
            .order_by("ward__municipality__municipality_name")
        )

        ward_counts = list(
            issues.values(
                "ward__ward_number",
                "ward__municipality__municipality_name"
            )
            .annotate(count=Count("id"))
            .order_by(
                "ward__municipality__municipality_name",
                "ward__ward_number"
            )
        )

        feedback = IssueFeedback.objects.filter(issue__in=issues)

        feedback_stats = feedback.aggregate(
            total_feedback=Count("id"),
            rated_feedback=Count("rating"),
            average_rating=Avg("rating")
        )

        return Response({
            "total_issues": total_issues,
            "status_counts": status_counts,
            "priority_counts": priority_counts,
            "category_counts": category_counts,
            "district_counts": district_counts,
            "municipality_counts": municipality_counts,
            "ward_counts": ward_counts,
            "most_affected_areas": build_most_affected_areas(issues),
            "resolution": build_resolution_stats(issues),
            "feedback": {
                "total_feedback": feedback_stats["total_feedback"],
                "rated_feedback": feedback_stats["rated_feedback"],
                "average_rating": (
                    float(feedback_stats["average_rating"])
                    if feedback_stats["average_rating"] is not None
                    else None
                )
            }
        })


class IssueImageListCreateView(generics.ListCreateAPIView):
    serializer_class = IssueImageSerializer
    parser_classes = [MultiPartParser, FormParser]

    def get_permissions(self):
        if self.request.method == 'GET':
            return [AllowAny()]
        return [IsAuthenticated()]

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return IssueImage.objects.none()

        issue = get_viewable_issue(self.kwargs['pk'], self.request.user)

        return IssueImage.objects.filter(
            issue=issue
        ).order_by('uploaded_at')

    def perform_create(self, serializer):
        # Hidden issues accept no new photos.
        issue = get_issue_for_interaction(
            self.kwargs['pk'],
            self.request.user,
        )

        user = self.request.user
        role_name = user.role.role_name if user.role else None
        image_type = self.request.data.get('image_type')

        if image_type == 'Reporter':
            if role_name != 'Registered User' or issue.user_id != user.id:
                raise PermissionDenied(
                    "Only the original reporter can upload reporter images."
                )

            if issue.status not in Issue.PRE_ASSIGNMENT_STATUSES:
                raise PermissionDenied(
                    "Reporter images can only be uploaded while the issue "
                    "is Submitted or Under Review."
                )

        elif image_type == 'Progress':
            if role_name == 'Municipality Staff':
                if issue.assigned_to_id != user.id:
                    raise PermissionDenied(
                        "You can only upload progress images for issues "
                        "assigned to you."
                    )

            elif role_name == 'District Admin':
                if (
                    user.district_id !=
                    issue.ward.municipality.district_id
                ):
                    raise PermissionDenied(
                        "You cannot upload images for issues outside "
                        "your district."
                    )

            elif role_name != 'Superadmin':
                raise PermissionDenied(
                    "You do not have permission to upload progress images."
                )

        else:
            raise ValidationError({
                'image_type': "Choose Reporter or Progress."
            })

        image_count = IssueImage.objects.filter(
            issue=issue,
            image_type=image_type
        ).count()

        if image_count >= 3:
            raise ValidationError(
                "A maximum of 3 images is allowed for this image type."
            )

        serializer.save(
            issue=issue,
            uploaded_by=user
        )


class IssueImageDetailView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(responses={(200, "image/*"): OpenApiTypes.BINARY})
    def get(self, request, pk):
        try:
            image = IssueImage.objects.select_related(
                'issue__ward__municipality'
            ).get(pk=pk)
        except IssueImage.DoesNotExist:
            raise NotFound("Image not found.")

        # Photos of hidden issues are often the reason they were hidden.
        if image.issue.is_hidden and not can_view_hidden_issue(
            request.user,
            image.issue,
        ):
            raise NotFound("Image not found.")

        # Images stored before the format allowlist are served as
        # downloads so the browser never renders an unexpected type.
        content_type = image.content_type

        if content_type not in ALLOWED_IMAGE_CONTENT_TYPES:
            content_type = 'application/octet-stream'

        return HttpResponse(
            bytes(image.image_data),
            content_type=content_type
        )


class IssueImageDeleteView(generics.DestroyAPIView):
    serializer_class = IssueImageSerializer
    permission_classes = [IsRegisteredUser]

    def get_queryset(self):
        return IssueImage.objects.filter(
            uploaded_by=self.request.user,
            image_type='Reporter',
            issue__user=self.request.user,
            issue__status__in=Issue.PRE_ASSIGNMENT_STATUSES
        )
