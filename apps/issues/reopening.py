from datetime import timedelta

from .models import IssueStatusHistory

# How long after an issue is resolved its reporter can ask to reopen it.
REOPEN_WINDOW_DAYS = 7


def get_reopen_deadline(issue):
    """
    When the reporter can no longer ask to reopen the issue: 7 days after
    it was last marked resolved. None if it was never marked resolved.
    """
    resolution = IssueStatusHistory.objects.filter(
        issue=issue,
        new_status='Resolved',
        entry_type=IssueStatusHistory.STATUS_CHANGE,
    ).order_by('-created_at').first()

    if resolution is None:
        return None

    return resolution.created_at + timedelta(days=REOPEN_WINDOW_DAYS)
