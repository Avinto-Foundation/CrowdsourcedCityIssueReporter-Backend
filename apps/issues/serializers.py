
from rest_framework import serializers

from .models import (
    Issue,
    IssueComment,
    IssueFlag,
    IssueSubscription,
    IssueNotification,
    IssueStatusHistory,
    IssueReopenRequest,
    IssueFeedback,
)


class IssueSerializer(serializers.ModelSerializer):
    vote_count = serializers.IntegerField(
        source='votes.count',
        read_only=True
    )

    class Meta:
        model = Issue
        fields = [
            'id',
            'category',
            'ward',
            'title',
            'description',
            'latitude',
            'longitude',
            'vote_count',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'created_at',
            'priority',
            'updated_at',
            'vote_count',
        ]

    def validate_category(self, value):
        if not value.is_active:
            raise serializers.ValidationError(
                "This category is currently inactive."
            )
        return value


class IssueAssignmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Issue
        fields = ['assigned_to']

    def validate_assigned_to(self, value):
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


class IssueFlagSerializer(serializers.ModelSerializer):
    class Meta:
        model = IssueFlag
        fields = [
            'id',
            'issue',
            'user',
            'reason',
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
            'changed_by',
            'remarks',
            'created_at',
        ]
        read_only_fields = fields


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
