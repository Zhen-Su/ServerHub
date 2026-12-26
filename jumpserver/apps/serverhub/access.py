"""Access revocation is independent of the user's browser and IdP session."""
import logging
from uuid import UUID

from django.db import transaction
from django.db.models import F
from django.urls import path
from rest_framework.response import Response
from terminal.models import Session
from users.models import User

from . import sessions
from .accounts import target
from .common import HubError, endpoint, fail, grant, lock_asset, log, require_access
from .models import AccessDenial, Lease, Member, PoolAsset, QueueEntry, SSHApproval

logger = logging.getLogger(__name__)


def revoke(user, actor, asset=None):
    # The caller holds the user lock used by session registration and booking.
    scope = {'user': user}
    approvals = SSHApproval.objects.filter(username=user.username)
    if asset:
        scope['asset'] = asset
        approvals = approvals.filter(target_id=asset.pk)
    else:
        # The queue worker may be converting an entry into a lease. Serialize
        # with it before deleting either, under the same user -> asset order.
        ids = set(QueueEntry.objects.filter(user=user).values_list('asset_id', flat=True))
        ids.update(Lease.objects.filter(user=user).values_list('asset_id', flat=True))
        for pk in sorted(ids):
            lock_asset(pk)
    approvals.delete()
    QueueEntry.objects.filter(**scope).delete()
    Lease.objects.filter(**scope).update(status='releasing')
    sessions.disconnect(user.pk, actor, asset.pk if asset else None)


def deactivate(user, actor):
    user.is_active = False
    user.save(update_fields=['is_active'])
    Member.objects.filter(user=user).update(session_version=F('session_version') + 1)
    grant().users.remove(user)
    revoke(user, actor)


@endpoint('GET', 'PATCH', admin=True)
@transaction.atomic
def access(request, user_id):
    user = target(user_id)
    if request.method == 'PATCH':
        try:
            asset_id = UUID(str(request.data.get('asset_id')))
        except ValueError:
            fail(422, '服务器编号无效')
        asset = lock_asset(asset_id)
        allowed = request.data.get('allowed')
        if not PoolAsset.objects.filter(asset=asset).exists() or type(allowed) is not bool:
            fail(422, '请确认服务器和权限')
        if allowed:
            AccessDenial.objects.filter(user=user, asset=asset).delete()
        else:
            AccessDenial.objects.get_or_create(user=user, asset=asset)
            revoke(user, request.user, asset)
        log(request.user, '恢复访问' if allowed else '收回访问', user.username, asset)
    rows = PoolAsset.objects.select_related('asset').order_by('asset__name')
    denied = set(AccessDenial.objects.filter(user=user).values_list('asset_id', flat=True))
    result = []
    for row in rows:
        allowed = row.pk not in denied
        effective = False
        if allowed:
            try:
                require_access(row.asset, user)
                effective = True
            except HubError:
                pass
        result.append(dict(id=row.pk, name=row.asset.name, ip=row.asset.address,
                           allowed=allowed, effective=effective))
    return Response({'assets': result})


def reconcile_access():
    # A successful OIDC login is not required to keep an existing terminal.
    # Recheck real grants, including explicit changes made in Core. Transient
    # errors are retried, never interpreted as proof of revocation.
    pairs = set(Session.objects.filter(is_finished=False).values_list('user_id', 'asset_id'))
    for model in (Lease, QueueEntry):
        pairs.update((str(uid), str(aid)) for uid, aid in model.objects.values_list('user_id', 'asset_id'))
    # Core's Session also records non-pool sessions with non-UUID identifiers.
    valid = set()
    for uid, aid in pairs:
        try:
            valid.add((UUID(str(uid)), UUID(str(aid))))
        except ValueError:
            continue
    if not valid:
        return
    users, targets = zip(*valid)
    members = {m.user_id: m.user for m in Member.objects.filter(user_id__in=users).select_related('user')}
    assets = {r.asset_id: r.asset for r in PoolAsset.objects.filter(asset_id__in=targets).select_related('asset')}
    for uid, aid in valid:
        if uid not in members or aid not in assets:
            continue
        try:
            require_access(assets[aid], members[uid])
        except HubError:
            with transaction.atomic():
                user = User.objects.select_for_update(no_key=True).get(pk=uid)
                asset = lock_asset(aid)
                try:
                    require_access(asset, user)
                except HubError:
                    revoke(user, 'ServerHub', asset)
        except Exception:
            logger.exception('暂时无法复查服务器权限，将稍后重试')


urlpatterns = [path('users/<uuid:user_id>/access', access)]
