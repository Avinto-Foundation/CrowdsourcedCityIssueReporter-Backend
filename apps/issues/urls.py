
from django.urls import path

from .views import (
    IssueCreateView,
    IssueDuplicateCheckView,
    IssueListView,
    IssueMapView,
    IssueHeatmapView,
    MyIssueListView,
    FollowedIssueListView,
    IssueDetailView,
    IssueUpdateDeleteView,
    IssueVoteView,
    IssueRemoveVoteView,
    IssueCommentListCreateView,
    IssueCommentDetailView,
    IssueCommentRemoveView,
    IssueFlagCreateView,
    IssueSubscriptionCreateView,
    IssueSubscriptionDeleteView,
    IssueNotificationListView,
    IssueNotificationMarkAsReadView,
    IssueNotificationUnreadCountView,
    IssueNotificationMarkAllAsReadView,
    AssignableStaffView,
    IssueAssignmentView,
    IssueAssignmentHistoryView,
    IssuePriorityHistoryView,
    IssueStatusHistoryView,
    AdminIssueListView,
    AdminIssueDetailView,
    StaffAssignedIssueListView,
    AdminIssueFlagListView,
    AdminReopenRequestListView,
    IssueFlagReviewView,
    IssueVisibilityView,
    IssuePriorityUpdateView,
    IssueStatusUpdateView,
    IssueAdminStatusUpdateView,
    IssueReopenRequestCreateView,
    IssueReopenRequestReviewView,
    IssueFeedbackCreateView,
    IssueDashboardView,
    IssueImageListCreateView,
    IssueImageDetailView,
    IssueImageDeleteView,
)

urlpatterns = [
    path('', IssueListView.as_view(), name='issue-list'),
    path('map/', IssueMapView.as_view(), name='issue-map'),
    path('heatmap/', IssueHeatmapView.as_view(), name='issue-heatmap'),

    path(
        'admin/',
        AdminIssueListView.as_view(),
        name='admin-issue-list'
    ),

    path(
        'admin/<int:pk>/',
        AdminIssueDetailView.as_view(),
        name='admin-issue-detail'
    ),

    path(
        'flags/',
        AdminIssueFlagListView.as_view(),
        name='admin-issue-flag-list'
    ),

    path(
        'flags/<int:pk>/review/',
        IssueFlagReviewView.as_view(),
        name='issue-flag-review'
    ),

    path(
        'assigned/',
        StaffAssignedIssueListView.as_view(),
        name='staff-assigned-issue-list'
    ),

    path(
        'mine/',
        MyIssueListView.as_view(),
        name='my-issue-list'
    ),

    path(
        'following/',
        FollowedIssueListView.as_view(),
        name='followed-issue-list'
    ),

    path(
        'dashboard/',
        IssueDashboardView.as_view(),
        name='issue-dashboard'
    ),

    path(
        'create/',
        IssueCreateView.as_view(),
        name='issue-create'
    ),

    path(
        'check-duplicates/',
        IssueDuplicateCheckView.as_view(),
        name='issue-duplicate-check'
    ),

    path(
        '<int:pk>/edit-delete/',
        IssueUpdateDeleteView.as_view(),
        name='issue-edit-delete'
    ),

    path(
        '<int:pk>/images/',
        IssueImageListCreateView.as_view(),
        name='issue-image-list-create'
    ),

    path(
        'images/<int:pk>/',
        IssueImageDetailView.as_view(),
        name='issue-image-detail'
    ),

    path(
        'images/<int:pk>/delete/',
        IssueImageDeleteView.as_view(),
        name='issue-image-delete'
    ),

    path(
        '<int:pk>/comments/',
        IssueCommentListCreateView.as_view(),
        name='issue-comment-list-create'
    ),

    path(
        'comments/<int:pk>/',
        IssueCommentDetailView.as_view(),
        name='issue-comment-detail'
    ),

    path(
        'comments/<int:pk>/remove/',
        IssueCommentRemoveView.as_view(),
        name='issue-comment-remove'
    ),

    path(
        '<int:pk>/flag/',
        IssueFlagCreateView.as_view(),
        name='issue-flag'
    ),

    path(
        '<int:pk>/subscribe/',
        IssueSubscriptionCreateView.as_view(),
        name='issue-subscribe'
    ),

    path(
        '<int:pk>/unsubscribe/',
        IssueSubscriptionDeleteView.as_view(),
        name='issue-unsubscribe'
    ),

    path(
        'notifications/',
        IssueNotificationListView.as_view(),
        name='issue-notification-list'
    ),

    path(
        'notifications/unread-count/',
        IssueNotificationUnreadCountView.as_view(),
        name='issue-notification-unread-count'
    ),

    path(
        'notifications/read-all/',
        IssueNotificationMarkAllAsReadView.as_view(),
        name='issue-notification-mark-all-read'
    ),

    path(
        'notifications/<int:pk>/read/',
        IssueNotificationMarkAsReadView.as_view(),
        name='issue-notification-mark-read'
    ),

    path(
        '<int:pk>/assign/',
        IssueAssignmentView.as_view(),
        name='issue-assign'
    ),
    path(
        '<int:pk>/assignable-staff/',
        AssignableStaffView.as_view(),
        name='issue-assignable-staff'
    ),

    path(
        '<int:pk>/visibility/',
        IssueVisibilityView.as_view(),
        name='issue-visibility'
    ),

    path(
        '<int:pk>/status-history/',
        IssueStatusHistoryView.as_view(),
        name='issue-status-history'
    ),

    path(
        '<int:pk>/assignment-history/',
        IssueAssignmentHistoryView.as_view(),
        name='issue-assignment-history'
    ),

    path(
        '<int:pk>/priority-history/',
        IssuePriorityHistoryView.as_view(),
        name='issue-priority-history'
    ),

    path(
        '<int:pk>/priority/',
        IssuePriorityUpdateView.as_view(),
        name='issue-priority-update'
    ),

    path(
        '<int:pk>/status/',
        IssueStatusUpdateView.as_view(),
        name='issue-status-update'
    ),

    path(
        '<int:pk>/admin-status/',
        IssueAdminStatusUpdateView.as_view(),
        name='issue-admin-status-update'
    ),

    path(
        '<int:pk>/reopen/',
        IssueReopenRequestCreateView.as_view(),
        name='issue-reopen-request'
    ),

    path(
        'reopen-requests/',
        AdminReopenRequestListView.as_view(),
        name='admin-reopen-request-list'
    ),

    path(
        'reopen-requests/<int:pk>/review/',
        IssueReopenRequestReviewView.as_view(),
        name='issue-reopen-request-review'
    ),

    path(
        '<int:pk>/feedback/',
        IssueFeedbackCreateView.as_view(),
        name='issue-feedback'
    ),

    path(
        '<int:pk>/vote/',
        IssueVoteView.as_view(),
        name='issue-vote'
    ),

    path(
        '<int:pk>/unvote/',
        IssueRemoveVoteView.as_view(),
        name='issue-unvote'
    ),

    path(
        '<int:pk>/',
        IssueDetailView.as_view(),
        name='issue-detail'
    ),
]
