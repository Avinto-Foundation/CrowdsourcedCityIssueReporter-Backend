
from django.urls import path

from .views import (
    IssueCreateView,
    IssueListView,
    IssueDetailView,
    IssueVoteView,
    IssueRemoveVoteView,
    IssueCommentListCreateView,
    IssueCommentDetailView,
    IssueFlagCreateView,
    IssueSubscriptionCreateView,
    IssueSubscriptionDeleteView,
    IssueNotificationListView,
    IssueNotificationMarkAsReadView,
    IssueAssignmentView,
    IssueStatusUpdateView,
)

urlpatterns = [
    path('', IssueListView.as_view(), name='issue-list'),
    path('create/', IssueCreateView.as_view(), name='issue-create'),

    path(
        '<int:pk>/comments/',
        IssueCommentListCreateView.as_view(),
        name='issue-comment-list-create'
    ),
    path(
        '<int:pk>/flag/',
        IssueFlagCreateView.as_view(),
        name='issue-flag'
    ),
    path(
        'comments/<int:pk>/',
        IssueCommentDetailView.as_view(),
        name='issue-comment-detail'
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
        '<int:pk>/status/',
        IssueStatusUpdateView.as_view(),
        name='issue-status-update'
    ),

    path('<int:pk>/vote/', IssueVoteView.as_view(), name='issue-vote'),
    path('<int:pk>/unvote/', IssueRemoveVoteView.as_view(), name='issue-unvote'),
    path('<int:pk>/', IssueDetailView.as_view(), name='issue-detail'),
]
