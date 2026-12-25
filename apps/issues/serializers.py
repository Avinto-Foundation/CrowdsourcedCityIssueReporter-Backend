
from django.conf import settings
from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field

from apps.geography.serializers import WardSerializer
from .models import (
    Issue,
    IssueImage,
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
from .reopening import get_reopen_deadline

# Public responses show approximate locations only (about 1 km).
# Exact coordinates remain stored in the database.
PUBLIC_COORDINATE_DECIMALS = 2

# Image formats accepted for issue photos. The content type is
# detected from the file itself by Pillow, not taken from the browser.
ALLOWED_IMAGE_CONTENT_TYPES = [
    'image/jpeg',
    'image/png',
    'image/webp',
]


def is_within_service_area(latitude, longitude):
    bounds = settings.ISSUE_LOCATION_BOUNDS

    return (
        bounds['min_latitude'] <= float(latitude) <= bounds['max_latitude']
        and bounds['min_longitude'] <= float(longitude)
        <= bounds['max_longitude']
    )


def get_vote_counts(issue):
    # List and detail querysets annotate both counts in the main query.
    # Fall back to counting for single issues that were not annotated.
    upvote_count = getattr(issue, 'upvote_count', None)
    downvote_count = getattr(issue, 'downvote_count', None)

    if upvote_count is None or downvote_count is None:
        upvote_count = issue.votes.filter(vote_type='Up').count()
        downvote_count = issue.votes.filter(vote_type='Down').count()

    return upvote_count, downvote_count


class VoteCountsMixin(serializers.Serializer):
    upvote_count = serializers.SerializerMethodField()
    downvote_count = serializers.SerializerMethodField()

    def get_upvote_count(self, obj) -> int:
        return get_vote_counts(obj)[0]

    def get_downvote_count(self, obj) -> int:
        return get_vote_counts(obj)[1]


def get_category_details(issue):
    return {
        'id': issue.category.id,
        'name_en': issue.category.category_name_en,
        'name_ne': issue.category.category_name_ne,
    }


class IssueSerializer(VoteCountsMixin, serializers.ModelSerializer):

    ward_details = WardSerializer(
        source='ward',
        read_only=True
    )

    category_details = serializers.SerializerMethodField()

    class Meta:
        model = Issue
        fields = [
            'id',
            'category',
            'category_details',
            'ward',
            'ward_details',
            'title',
            'description',
            'latitude',
            'longitude',
            'status',
            'priority',
            'is_hidden',
            'upvote_count',
            'downvote_count',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'created_at',
            'status',
            'priority',
            'is_hidden',
            'updated_at',
            'upvote_count',
            'downvote_count',
        ]

    def get_category_details(self, obj) -> dict:
        return get_category_details(obj)

    def validate_category(self, value):
        if not value.is_active:
            raise serializers.ValidationError(
                "This category is currently inactive."
            )
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)

        # A partial update may change only one coordinate.
        latitude = attrs.get(
            'latitude',
            getattr(self.instance, 'latitude', None)
        )
        longitude = attrs.get(
            'longitude',
            getattr(self.instance, 'longitude', None)
        )

        if latitude is not None and longitude is not None:
            if not is_within_service_area(latitude, longitude):
                raise serializers.ValidationError({
                    'location': (
                        "The issue location must be within the Kathmandu "
                        "Valley (Kathmandu, Lalitpur or Bhaktapur)."
                    )
                })

        return attrs


class PublicIssueSerializer(VoteCountsMixin, serializers.ModelSerializer):

    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()

    ward_details = WardSerializer(
        source='ward',
        read_only=True
    )

    category_details = serializers.SerializerMethodField()

    class Meta:
        model = Issue
        fields = [
            'id',
            'category',
            'category_details',
            'ward',
            'ward_details',
            'title',
            'description',
            'latitude',
            'longitude',
            'status',
            'priority',
            'upvote_count',
            'downvote_count',
            'created_at',
            'updated_at',
        ]

    def get_category_details(self, obj) -> dict:
        return get_category_details(obj)

    def get_latitude(self, obj) -> float:
        return round(float(obj.latitude), PUBLIC_COORDINATE_DECIMALS)

    def get_longitude(self, obj) -> float:
        return round(float(obj.longitude), PUBLIC_COORDINATE_DECIMALS)


class IssueMapSerializer(serializers.ModelSerializer):
    category = serializers.SerializerMethodField()
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()

    class Meta:
        model = Issue
        fields = [
            'id',
            'title',
            'category',
            'status',
            'priority',
            'latitude',
            'longitude',
            'created_at',
        ]

    def get_category(self, obj) -> dict:
        return {
            'id': obj.category.id,
            'name_en': obj.category.category_name_en,
            'name_ne': obj.category.category_name_ne,
        }

    def get_latitude(self, obj) -> float:
        return round(float(obj.latitude), PUBLIC_COORDINATE_DECIMALS)

    def get_longitude(self, obj) -> float:
        return round(float(obj.longitude), PUBLIC_COORDINATE_DECIMALS)


class IssueAssignmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Issue
        fields = ['assigned_to']
        extra_kwargs = {
            'assigned_to': {
                'required': True,
                'allow_null': False,
            },
        }

    def validate(self, attrs):
        if self.instance.status in Issue.RESOLVED_STATUSES:
            raise serializers.ValidationError(
                f"{self.instance.status} issues cannot be reassigned."
            )

        return attrs

    def validate_assigned_to(self, value):
        if not value.is_active:
            raise serializers.ValidationError(
                "Issues cannot be assigned to inactive accounts."
            )

        if value.role.role_name != "Municipality Staff":
            raise serializers.ValidationError(
                "Issues can only be assigned to Municipality Staff."
            )

        issue = self.instance

        if value.municipality_id != issue.ward.municipality_id:
            raise serializers.ValidationError(
                "The staff member must belong to the issue's municipality."
            )

        return value


class IssueCommentSerializer(serializers.ModelSerializer):
    class Meta:
        model = IssueComment
        fields = [
            'id',
            'issue',
            'user',
            'content',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'issue',
            'user',
            'created_at',
            'updated_at',
        ]


class IssueCommentRemovalSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True)


class IssueFlagSerializer(serializers.ModelSerializer):
    class Meta:
        model = IssueFlag
        fields = [
            'id',
            'issue',
            'user',
            'reason',
            'details',
            'status',
            'created_at',
        ]
        read_only_fields = [
            'id',
            'issue',
            'user',
            'status',
            'created_at',
        ]


class IssueSubscriptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = IssueSubscription
        fields = [
            'id',
            'issue',
            'user',
            'created_at',
        ]
        read_only_fields = [
            'id',
            'issue',
            'user',
            'created_at',
        ]


class IssueNotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = IssueNotification
        fields = [
            'id',
            'issue',
            'recipient',
            'message',
            'is_read',
            'created_at',
        ]
        read_only_fields = [
            'id',
            'issue',
            'recipient',
            'message',
            'created_at',
        ]


class IssueStatusHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = IssueStatusHistory
        fields = [
            'id',
            'issue',
            'previous_status',
            'new_status',
            'entry_type',
            'changed_by',
            'remarks',
            'created_at',
        ]
        read_only_fields = fields


class PublicIssueStatusHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = IssueStatusHistory
        fields = [
            'id',
            'previous_status',
            'new_status',
            'entry_type',
            'created_at',
        ]
        read_only_fields = fields


class InternalIssueStatusHistorySerializer(serializers.ModelSerializer):
    changed_by = serializers.SerializerMethodField()

    class Meta:
        model = IssueStatusHistory
        fields = [
            'id',
            'previous_status',
            'new_status',
            'entry_type',
            'changed_by',
            'remarks',
            'created_at',
        ]
        read_only_fields = fields

    def get_changed_by(self, obj) -> dict | None:
        return get_user_summary(obj.changed_by)


class IssuePriorityUpdateSerializer(serializers.Serializer):
    priority = serializers.ChoiceField(choices=Issue.PRIORITY_CHOICES)
    remarks = serializers.CharField(required=False, allow_blank=True)


class IssuePriorityHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = IssuePriorityHistory
        fields = [
            'id',
            'issue',
            'previous_priority',
            'new_priority',
            'remarks',
            'created_at',
        ]
        read_only_fields = fields


class PublicIssuePriorityHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = IssuePriorityHistory
        fields = [
            'id',
            'previous_priority',
            'new_priority',
            'created_at',
        ]
        read_only_fields = fields


class InternalIssuePriorityHistorySerializer(serializers.ModelSerializer):
    changed_by = serializers.SerializerMethodField()

    class Meta:
        model = IssuePriorityHistory
        fields = [
            'id',
            'previous_priority',
            'new_priority',
            'changed_by',
            'remarks',
            'created_at',
        ]
        read_only_fields = fields

    def get_changed_by(self, obj) -> dict | None:
        return get_user_summary(obj.changed_by)


def get_user_summary(user):
    if user is None:
        return None

    return {
        'id': user.id,
        'full_name': user.full_name,
        'role': user.role.role_name,
    }


class PublicIssueDetailSerializer(PublicIssueSerializer):
    """
    Public issue details plus the requesting user's own relationship to
    it: their vote, whether they follow or flagged it, and whether they
    reported it. These describe only the requesting user, so they reveal
    nothing about anyone else; guests get null and false.

    is_hidden is only ever true for the reporter and responsible staff:
    everyone else gets a 404 for a hidden issue.

    The reporter is also told what they can still do once it is resolved:
    until when they can ask to reopen it, whether a request is pending,
    and whether they gave feedback. Everyone else gets null and false.
    """
    user_vote = serializers.SerializerMethodField()
    is_subscribed = serializers.SerializerMethodField()
    has_flagged = serializers.SerializerMethodField()
    is_reporter = serializers.SerializerMethodField()
    reopen_deadline = serializers.SerializerMethodField()
    has_pending_reopen_request = serializers.SerializerMethodField()
    has_given_feedback = serializers.SerializerMethodField()

    class Meta(PublicIssueSerializer.Meta):
        fields = PublicIssueSerializer.Meta.fields + [
            'user_vote',
            'is_subscribed',
            'has_flagged',
            'is_reporter',
            'is_hidden',
            'reopen_deadline',
            'has_pending_reopen_request',
            'has_given_feedback',
        ]

    def get_request_user(self):
        request = self.context.get('request')

        if request is None or not request.user.is_authenticated:
            return None

        return request.user

    def get_user_vote(self, obj) -> str | None:
        user = self.get_request_user()

        if user is None:
            return None

        return obj.votes.filter(
            user=user
        ).values_list('vote_type', flat=True).first()

    def get_is_subscribed(self, obj) -> bool:
        user = self.get_request_user()

        return user is not None and IssueSubscription.objects.filter(
            issue=obj,
            user=user,
        ).exists()

    def get_has_flagged(self, obj) -> bool:
        user = self.get_request_user()

        return user is not None and IssueFlag.objects.filter(
            issue=obj,
            user=user,
        ).exists()

    def get_is_reporter(self, obj) -> bool:
        user = self.get_request_user()

        return user is not None and obj.user_id == user.id

    @extend_schema_field(serializers.DateTimeField(allow_null=True))
    def get_reopen_deadline(self, obj):
        # Only a resolved issue can be reopened, and only by its reporter.
        if obj.status != 'Resolved' or not self.get_is_reporter(obj):
            return None

        deadline = get_reopen_deadline(obj)

        if deadline is None:
            return None

        return serializers.DateTimeField().to_representation(deadline)

    def get_has_pending_reopen_request(self, obj) -> bool:
        return self.get_is_reporter(obj) and IssueReopenRequest.objects.filter(
            issue=obj,
            user_id=obj.user_id,
            status='Pending',
        ).exists()

    def get_has_given_feedback(self, obj) -> bool:
        return self.get_is_reporter(obj) and IssueFeedback.objects.filter(
            issue=obj,
            user_id=obj.user_id,
        ).exists()


class IssueVoteSerializer(serializers.Serializer):
    vote_type = serializers.ChoiceField(
        choices=['Up', 'Down'],
        default='Up'
    )


class AdminIssueSerializer(IssueSerializer):
    """
    Full issue details for staff and administrators responsible for it,
    including the reporter, the assignee and the exact location.
    """
    reporter = serializers.SerializerMethodField()
    assigned_to_details = serializers.SerializerMethodField()

    class Meta(IssueSerializer.Meta):
        fields = IssueSerializer.Meta.fields + [
            'reporter',
            'assigned_to',
            'assigned_to_details',
        ]
        read_only_fields = fields

    def get_reporter(self, obj) -> dict:
        return {
            'id': obj.user.id,
            'full_name': obj.user.full_name,
            'email': obj.user.email,
        }

    def get_assigned_to_details(self, obj) -> dict | None:
        return get_user_summary(obj.assigned_to)


class AdminIssueFlagSerializer(serializers.ModelSerializer):
    issue = serializers.SerializerMethodField()
    flagged_by = serializers.SerializerMethodField()
    reviewed_by = serializers.SerializerMethodField()

    class Meta:
        model = IssueFlag
        fields = [
            'id',
            'issue',
            'flagged_by',
            'reason',
            'details',
            'status',
            'reviewed_by',
            'reviewed_at',
            'review_notes',
            'created_at',
        ]
        read_only_fields = fields

    def get_issue(self, obj) -> dict:
        return {
            'id': obj.issue.id,
            'title': obj.issue.title,
            'status': obj.issue.status,
            'is_hidden': obj.issue.is_hidden,
        }

    def get_flagged_by(self, obj) -> dict | None:
        return get_user_summary(obj.user)

    def get_reviewed_by(self, obj) -> dict | None:
        return get_user_summary(obj.reviewed_by)


class AdminReopenRequestSerializer(serializers.ModelSerializer):
    """
    Reopening request as shown in the admin review list.
    """
    issue = serializers.SerializerMethodField()
    requested_by = serializers.SerializerMethodField()
    reviewed_by = serializers.SerializerMethodField()

    class Meta:
        model = IssueReopenRequest
        fields = [
            'id',
            'issue',
            'requested_by',
            'reason',
            'status',
            'reviewed_by',
            'review_remarks',
            'created_at',
            'reviewed_at',
        ]
        read_only_fields = fields

    def get_issue(self, obj) -> dict:
        return {
            'id': obj.issue.id,
            'title': obj.issue.title,
            'status': obj.issue.status,
            'priority': obj.issue.priority,
        }

    def get_requested_by(self, obj) -> dict | None:
        return get_user_summary(obj.user)

    def get_reviewed_by(self, obj) -> dict | None:
        return get_user_summary(obj.reviewed_by)


class IssueFlagReviewSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=['Reviewed', 'Dismissed'])
    hide_issue = serializers.BooleanField(default=False)
    notes = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        if attrs['status'] == 'Dismissed' and attrs['hide_issue']:
            raise serializers.ValidationError(
                {"hide_issue": "A dismissed flag cannot hide the issue."}
            )

        return attrs


class IssueVisibilitySerializer(serializers.Serializer):
    is_hidden = serializers.BooleanField()


class IssueAssignmentHistorySerializer(serializers.ModelSerializer):
    previous_assignee = serializers.SerializerMethodField()
    new_assignee = serializers.SerializerMethodField()
    assigned_by = serializers.SerializerMethodField()

    class Meta:
        model = IssueAssignmentHistory
        fields = [
            'id',
            'issue',
            'previous_assignee',
            'new_assignee',
            'assigned_by',
            'created_at',
        ]
        read_only_fields = fields

    def get_previous_assignee(self, obj) -> dict | None:
        return get_user_summary(obj.previous_assignee)

    def get_new_assignee(self, obj) -> dict | None:
        return get_user_summary(obj.new_assignee)

    def get_assigned_by(self, obj) -> dict | None:
        return get_user_summary(obj.assigned_by)


class IssueReopenRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = IssueReopenRequest
        fields = [
            'id',
            'issue',
            'user',
            'reason',
            'status',
            'reviewed_by',
            'review_remarks',
            'created_at',
            'reviewed_at',
        ]
        read_only_fields = [
            'id',
            'issue',
            'user',
            'status',
            'reviewed_by',
            'review_remarks',
            'created_at',
            'reviewed_at',
        ]


class IssueFeedbackSerializer(serializers.ModelSerializer):
    class Meta:
        model = IssueFeedback
        fields = [
            'id',
            'issue',
            'user',
            'rating',
            'comment',
            'created_at',
        ]
        read_only_fields = [
            'id',
            'issue',
            'user',
            'created_at',
        ]


class IssueImageSerializer(serializers.ModelSerializer):
    image = serializers.ImageField(write_only=True)

    class Meta:
        model = IssueImage
        fields = [
            'id',
            'issue',
            'uploaded_by',
            'image',
            'file_name',
            'content_type',
            'image_type',
            'uploaded_at',
        ]
        read_only_fields = [
            'id',
            'issue',
            'uploaded_by',
            'file_name',
            'content_type',
            'uploaded_at',
        ]

    def validate_image(self, value):
        max_size = 5 * 1024 * 1024  # 5 MB

        if value.size > max_size:
            raise serializers.ValidationError(
                "Image size cannot exceed 5 MB."
            )

        if value.content_type not in ALLOWED_IMAGE_CONTENT_TYPES:
            raise serializers.ValidationError(
                "Only JPEG, PNG and WebP images are allowed."
            )

        return value

    def create(self, validated_data):
        image = validated_data.pop('image')

        return IssueImage.objects.create(
            **validated_data,
            image_data=image.read(),
            file_name=image.name,
            content_type=image.content_type or 'application/octet-stream',
        )
