from django.db import migrations


REASON_CHOICES = ['Inappropriate', 'Fake', 'Duplicate', 'Misleading']
DEFAULT_REASON = 'Inappropriate'


def convert_flag_reasons(apps, schema_editor):
    """
    Map free-text flag reasons to the fixed choices.

    Reasons that do not match a choice keep their original text in
    ``details`` so nothing written by the user is lost.
    """
    IssueFlag = apps.get_model('issues', 'IssueFlag')
    choices_by_lowercase = {choice.lower(): choice for choice in REASON_CHOICES}

    for flag in IssueFlag.objects.all():
        original_reason = (flag.reason or '').strip()
        matched_reason = choices_by_lowercase.get(original_reason.lower())

        if matched_reason:
            flag.reason = matched_reason
        else:
            flag.reason = DEFAULT_REASON

            if original_reason and not flag.details:
                flag.details = original_reason

        flag.save(update_fields=['reason', 'details'])


class Migration(migrations.Migration):

    dependencies = [
        ('issues', '0014_issue_flag_moderation_fields'),
    ]

    operations = [
        migrations.RunPython(
            convert_flag_reasons,
            migrations.RunPython.noop,
        ),
    ]
