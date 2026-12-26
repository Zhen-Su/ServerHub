"""Read active sessions from Core. Do not expose session IDs, IPs or tickets."""
from collections import defaultdict
from datetime import timedelta
from uuid import UUID

from django.utils import timezone
from terminal.const import TaskNameType
from terminal.models import Session, Task
from users.models import User


def live(asset_id):
    return Session.objects.filter(asset_id=str(asset_id), is_finished=False)


def describe_many(asset_ids, user):
    grouped = defaultdict(list)
    rows = list(Session.objects.filter(
        asset_id__in=[str(pk) for pk in asset_ids], is_finished=False,
    ).order_by('date_start', 'id').values(
        'asset_id', 'user_id', 'user', 'account', 'protocol', 'date_start',
    ))
    # Session.user_id is a string snapshot, even if the original user no longer exists.
    ids = set()
    for row in rows:
        try:
            ids.add(UUID(row['user_id']))
        except ValueError:
            continue
    people = {str(pk): (name, username) for pk, name, username in
              User.objects.filter(pk__in=ids).values_list('pk', 'name', 'username')}
    for row in rows:
        uid = row['user_id']
        name, username = people.get(uid, (row['user'] or '未关联用户', ''))
        account = row['account']
        label, sep, login = account.partition('(')
        if sep and login == label + ')':
            account = label
        grouped[row['asset_id']].append({
            'user_id': uid or None, 'user_name': name, 'username': username,
            'mine': uid == str(user.pk), 'account': account,
            'protocol': row['protocol'], 'started_at': row['date_start'],
        })
    return grouped


def describe(asset_id, user):
    return describe_many([asset_id], user)[str(asset_id)]


def disconnect_holder(lease, actor):
    """Return True only after Core confirms the holder's last session has closed."""
    return disconnect(lease.user_id, actor, lease.asset_id)


def disconnect(user_id, actor, asset_id=None):
    from terminal.api.session.task import create_sessions_tasks

    rows = Session.objects.filter(user_id=str(user_id), is_finished=False)
    if asset_id is not None:
        rows = rows.filter(asset_id=str(asset_id))
    ids = {str(pk) for pk in rows.values_list('id', flat=True)}
    if not ids:
        return True

    # Core publishes these tasks to KoKo on commit. A completed task is not
    # sufficient proof of a closed session, so the next tick checks again.
    recent = set(Task.objects.filter(
        name=TaskNameType.kill_session, args__in=ids,
        date_created__gte=timezone.now() - timedelta(seconds=20),
    ).values_list('args', flat=True))
    if ids - recent:
        create_sessions_tasks(sorted(ids - recent), actor)
    return False
