
from django.db import models, transaction
from django.db.models import Q
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny

from .models import (
    Issue,
    IssueVote,
    IssueComment,
    IssueFlag,
    IssueSubscription,
    IssueNotification,
    IssueStatusHistory,
)

from .serializers import (
    IssueSerializer,
    IssueAssignmentSerializer,
    IssueCommentSerializer,
    IssueFlagSerializer,
    IssueSubscriptionSerializer,
    IssueNotificationSerializer,
    IssueStatusHistorySerializer,
)

from .permissions import (
    IsRegisteredUser,
    IsDistrictAdminOrSuperadmin,
    IsMunicipalityStaff,
)


class IssueCreateView(generics.CreateAPIView):
    queryset = Issue.objects.all()
    serializer_class = IssueSerializer
    permission_classes = [IsRegisteredUser]

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class IssueListView(generics.ListAPIView):
    serializer_class = IssueSerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        queryset = Issue.objects.all().order_by('-created_at')

        category_id = self.request.query_params.get('category')
        district_id = self.request.query_params.get('district')
        municipality_id = self.request.query_params.get('municipality')
        ward_id = self.request.query_params.get('ward')
        search_query = self.request.query_params.get('search')
        status_value = self.request.query_params.get('status')
        sort_by = self.request.query_params.get('sort', 'newest')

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

        if search_query:
            queryset = queryset.filter(
                Q(title__icontains=search_query) |
                Q(description__icontains=search_query)
            )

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
            queryset = queryset.annotate(
                vote_count=models.Count('votes')
            ).order_by('-vote_count', '-created_at')

        else:
            queryset = queryset.order_by('-created_at')

        return queryset


class IssueDetailView(generics.RetrieveAPIView):
    queryset = Issue.objects.all()
    serializer_class = IssueSerializer
    permission_classes = [AllowAny]


class IssueVoteView(APIView):
    permission_classes = [IsRegisteredUser]

    def post(self, request, pk):
        try:
            issue = Issue.objects.get(pk=pk)
        except Issue.DoesNotExist:
            return Response(
                {"detail": "Issue not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        vote, created = IssueVote.objects.get_or_create(
            issue=issue,
            user=request.user
        )

        if not created:
            return Response(
                {"detail": "You have already upvoted this issue."},
                status=status.HTTP_400_BAD_REQUEST
            )

        return Response(
            {"detail": "Issue upvoted successfully."},
            status=status.HTTP_201_CREATED
        )


class IssueRemoveVoteView(APIView):
    permission_classes = [IsRegisteredUser]

    def delete(self, request, pk):
        try:
            vote = IssueVote.objects.get(
                issue_id=pk,
                user=request.user
            )
        except IssueVote.DoesNotExist:
            return Response(
                {"detail": "You have not upvoted this issue."},
                status=status.HTTP_404_NOT_FOUND
            )

        vote.delete()

        return Response(
            {"detail": "Upvote removed successfully."},
            status=status.HTTP_200_OK
        )


class IssueCommentListCreateView(generics.ListCreateAPIView):
    serializer_class = IssueCommentSerializer

    def get_permissions(self):
        if self.request.method == 'GET':
            return [AllowAny()]
        return [IsRegisteredUser()]

    def get_queryset(self):
        return IssueComment.objects.filter(
            issue_id=self.kwargs['pk']
        ).order_by('created_at')

    def perform_create(self, serializer):
        try:
            issue = Issue.objects.get(pk=self.kwargs['pk'])
        except Issue.DoesNotExist:
            from rest_framework.exceptions import NotFound
            raise NotFound("Issue not found.")

        serializer.save(
            issue=issue,
            user=self.request.user
        )


class IssueCommentDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = IssueCommentSerializer
    permission_classes = [IsRegisteredUser]

    def get_queryset(self):
        return IssueComment.objects.filter(
            user=self.request.user
        )


class IssueFlagCreateView(generics.CreateAPIView):
    serializer_class = IssueFlagSerializer
    permission_classes = [IsRegisteredUser]

    def perform_create(self, serializer):
        try:
            issue = Issue.objects.get(pk=self.kwargs['pk'])
        except Issue.DoesNotExist:
            from rest_framework.exceptions import NotFound
            raise NotFound("Issue not found.")

        if IssueFlag.objects.filter(
            issue=issue,
            user=self.request.user
        ).exists():
            from rest_framework.exceptions import ValidationError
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
        try:
            issue = Issue.objects.get(pk=self.kwargs['pk'])
        except Issue.DoesNotExist:
            from rest_framework.exceptions import NotFound
            raise NotFound("Issue not found.")

        if IssueSubscription.objects.filter(
            issue=issue,
            user=self.request.user
        ).exists():
            from rest_framework.exceptions import ValidationError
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
            from rest_framework.exceptions import NotFound
            raise NotFound("You are not subscribed to this issue.")


class IssueNotificationListView(generics.ListAPIView):
    serializer_class = IssueNotificationSerializer
    permission_classes = [IsRegisteredUser]

    def get_queryset(self):
        return IssueNotification.objects.filter(
            recipient=self.request.user
        ).order_by('-created_at')


class IssueNotificationMarkAsReadView(generics.UpdateAPIView):
    serializer_class = IssueNotificationSerializer
    permission_classes = [IsRegisteredUser]
    http_method_names = ['patch']

    def get_queryset(self):
        return IssueNotification.objects.filter(
            recipient=self.request.user
        )

    def perform_update(self, serializer):
        serializer.save(is_read=True)


class IssueAssignmentView(APIView):
    permission_classes = [IsDistrictAdminOrSuperadmin]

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
                data=request.data,
                partial=True
            )

            serializer.is_valid(raise_exception=True)
            serializer.save()

            if issue.status in ['Submitted', 'Under Review']:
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

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

class IssueStatusUpdateView(APIView):
    permission_classes = [IsMunicipalityStaff]

    ALLOWED_TRANSITIONS = {
        'Assigned': ['In Progress'],
        'In Progress': ['Resolved'],
    }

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

        return Response(
            IssueStatusHistorySerializer(history).data,
            status=status.HTTP_200_OK
        )
