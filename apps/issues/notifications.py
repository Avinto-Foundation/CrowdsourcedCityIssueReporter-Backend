from .models import IssueNotification


def short_title(issue, max_length=60):
    title = issue.title

    if len(title) <= max_length:
        return title

    return title[:max_length - 3].rstrip() + '...'


def notify_users(issue, recipients, message, exclude=None):
    """
    Create one in-app notification for each recipient.

    Duplicate recipients are removed, and the user who performed the
    action (``exclude``) is never notified about their own action.
    """
    excluded_ids = {
        user.pk for user in (exclude or []) if user is not None
    }

    unique_recipients = {}

    for user in recipients:
        if user is None or user.pk in excluded_ids:
            continue

        unique_recipients[user.pk] = user

    IssueNotification.objects.bulk_create([
        IssueNotification(
            issue=issue,
            recipient=user,
            message=message,
        )
        for user in unique_recipients.values()
    ])


def get_subscribers(issue):
    return [
        subscription.user
        for subscription in issue.subscriptions.select_related('user')
    ]


def notify_issue_submitted(issue):
    notify_users(
        issue,
        [issue.user],
        f'Your issue #{issue.id} "{short_title(issue)}" '
        'has been submitted.',
    )


def notify_issue_assigned(issue, assigned_by):
    notify_users(
        issue,
        [issue.assigned_to],
        f'Issue #{issue.id} "{short_title(issue)}" '
        'has been assigned to you.',
        exclude=[assigned_by],
    )


def notify_status_changed(issue, previous_status, changed_by,
                          exclude=None):
    """
    Notify the reporter and subscribers that an issue's status changed.
    """
    if issue.status == 'Resolved':
        reporter_message = (
            f'Your issue #{issue.id} "{short_title(issue)}" has been '
            'resolved. You can request reopening within 7 days or '
            'leave feedback.'
        )
    else:
        reporter_message = (
            f'Your issue #{issue.id} "{short_title(issue)}" changed '
            f'from {previous_status} to {issue.status}.'
        )

    excluded_users = [changed_by] + list(exclude or [])

    notify_users(
        issue,
        [issue.user],
        reporter_message,
        exclude=excluded_users,
    )

    notify_users(
        issue,
        get_subscribers(issue),
        f'Issue #{issue.id} "{short_title(issue)}" you follow changed '
        f'from {previous_status} to {issue.status}.',
        exclude=excluded_users + [issue.user],
    )


def notify_priority_changed(issue, previous_priority, changed_by):
    notify_users(
        issue,
        [issue.user],
        f'The priority of your issue #{issue.id} "{short_title(issue)}" '
        f'changed from {previous_priority} to {issue.priority}.',
        exclude=[changed_by],
    )

    notify_users(
        issue,
        get_subscribers(issue),
        f'The priority of issue #{issue.id} "{short_title(issue)}" you '
        f'follow changed from {previous_priority} to {issue.priority}.',
        exclude=[changed_by, issue.user],
    )


def notify_visibility_changed(issue, changed_by):
    if issue.is_hidden:
        message = (
            f'Your issue #{issue.id} "{short_title(issue)}" has been '
            'hidden from public view after a moderation review.'
        )
    else:
        message = (
            f'Your issue #{issue.id} "{short_title(issue)}" is visible '
            'to the public again.'
        )

    notify_users(issue, [issue.user], message, exclude=[changed_by])


def notify_comment_removed(comment, removed_by):
    issue = comment.issue
    message = (
        f'Your comment on issue #{issue.id} "{short_title(issue)}" was '
        'removed by a moderator.'
    )

    if comment.removal_reason:
        reason = comment.removal_reason

        if len(message) + len(reason) + 9 > 255:
            reason = reason[:255 - len(message) - 12].rstrip() + '...'

        message = f'{message} Reason: {reason}'

    notify_users(issue, [comment.user], message, exclude=[removed_by])


def notify_new_comment(issue, comment):
    notify_users(
        issue,
        [issue.user],
        f'New comment on your issue #{issue.id} "{short_title(issue)}".',
        exclude=[comment.user],
    )
