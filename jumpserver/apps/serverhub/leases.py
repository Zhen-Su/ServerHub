"""All state transitions and native session registration serialize on Asset."""
import logging
from collections import defaultdict
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.urls import path
from django.utils import timezone
from rest_framework.response import Response
from users.models import User

from . import sessions
from .common import HubError, endpoint, fail, is_admin, lock_asset, log, require_access
from .health import health_data, require_online
from .models import AccessDenial, Lease, PoolAsset, QueueEntry


logger = logging.getLogger(__name__)
MIN_MINUTES = 15
MAX_MINUTES = 480


def duration(data):
    minutes = data.get('minutes') if isinstance(data, dict) else None
    if type(minutes) is not int or not MIN_MINUTES <= minutes <= MAX_MINUTES:
        fail(422, '独占时长应为 15 至 480 分钟的整数')
    return minutes


def booking(request, asset_id):
    minutes = duration(request.data)
    purpose = request.data.get('purpose')
    if not isinstance(purpose, str) or not 1 <= len(purpose.strip()) <= 200 or '\0' in purpose:
        fail(422, '请填写 1 至 200 个字符的使用用途')

    # Serialize with account deactivation. Always lock the user before the asset.
    user = User.objects.select_for_update(no_key=True).get(pk=request.user.pk)
    if not user.is_valid:
        fail(403, '该账号已停用或过期')
    asset = lock_asset(asset_id)
    if not asset.is_active or not PoolAsset.objects.filter(asset=asset).exists():
        fail(404, '服务器不在可用资源池')
    require_access(asset, user)
    require_online(asset)
    return asset, user, minutes, purpose.strip()


def reserve(asset, user, minutes, purpose):
    now = timezone.now()
    lease = Lease.objects.create(
        asset=asset, user=user, minutes=minutes, purpose=purpose,
        started_at=now, expires_at=now + timedelta(minutes=minutes), status='busy',
    )
    log(user, '申请独占', f'{purpose} · {minutes} 分钟', asset)
    return lease


def locked_record(model, pk):
    # The provisional lookup is only to find the lock; re-fetch by exact ID.
    asset_id = model.objects.filter(pk=pk).values_list('asset_id', flat=True).first()
    if not asset_id:
        fail(404, '记录已结束，请查看最新状态')
    asset = lock_asset(asset_id)
    record = model.objects.select_related('user').filter(pk=pk, asset=asset).first()
    if not record:
        fail(409, '状态已变化，请重新确认')
    return asset, record


@endpoint('GET')
def asset_sessions(request, asset_id):
    if not PoolAsset.objects.filter(asset_id=asset_id).exists():
        fail(404, '服务器不在可用资源池')
    if AccessDenial.objects.filter(user=request.user, asset_id=asset_id).exists():
        fail(403, '服务器访问权限已收回')
    now = timezone.now()
    return Response({'sessions': sessions.describe(asset_id, request.user), 'sessions_at': now})


@endpoint('POST')
@transaction.atomic
def claim(request, asset_id):
    asset, user, minutes, purpose = booking(request, asset_id)
    if Lease.objects.filter(asset=asset).exists() or QueueEntry.objects.filter(asset=asset).exists():
        fail(409, '服务器已被独占或已有成员排队')
    others = [s for s in sessions.describe(asset_id, user) if not s['mine']]
    if others:
        return Response({
            'detail': '当前有其他人在线，请等待对方断开后再独占',
            'sessions': others, 'sessions_at': timezone.now(),
        }, status=409)
    lease = reserve(asset, user, minutes, purpose)
    return Response({'id': lease.pk}, status=201)


@endpoint('POST')
@transaction.atomic
def enqueue(request, asset_id):
    asset, user, minutes, purpose = booking(request, asset_id)
    lease = Lease.objects.filter(asset=asset).first()
    if lease:
        if lease.status != 'busy' or lease.expires_at <= timezone.now():
            fail(409, '服务器正在交接，请稍后重试')
        if lease.user_id == user.pk:
            fail(409, '你正在独占这台服务器')
    queue = QueueEntry.objects.filter(asset=asset)
    if queue.filter(user=user).exists():
        fail(409, '你已在这台服务器的队列中')
    if not lease and not queue.exists() and not sessions.live(asset_id).exclude(user_id=str(user.pk)).exists():
        fail(409, '已无其他人在线，请直接申请独占')

    entry = QueueEntry.objects.create(asset=asset, user=user, minutes=minutes, purpose=purpose)
    log(user, '加入排队', f'{purpose} · {minutes} 分钟', asset)
    return Response({'id': entry.pk}, status=201)


@endpoint('DELETE')
@transaction.atomic
def cancel(request, entry_id):
    asset, entry = locked_record(QueueEntry, entry_id)
    if entry.user_id != request.user.pk and not is_admin(request.user):
        fail(403, '不能取消其他用户的排队')
    log(request.user, '取消排队', f'{entry.user.name} · {entry.purpose}', asset)
    entry.delete()
    return Response({'ok': True})


@endpoint('POST')
@transaction.atomic
def extend(request, lease_id):
    minutes = duration(request.data)
    asset, lease = locked_record(Lease, lease_id)
    if lease.user_id != request.user.pk:
        fail(403, '只能续期自己的服务器')
    if QueueEntry.objects.filter(asset=asset).exists():
        fail(409, '已有成员排队，暂不支持续期')
    if not asset.is_active or not PoolAsset.objects.filter(asset=asset).exists():
        fail(409, '服务器不在可用资源池')
    require_access(asset, request.user)
    require_online(asset)
    if lease.status != 'busy' or lease.expires_at <= timezone.now():
        fail(409, '当前独占已到期或正在释放')
    expires_at = lease.expires_at + timedelta(minutes=minutes)
    if expires_at > lease.started_at + timedelta(minutes=MAX_MINUTES):
        fail(409, '单次独占累计不能超过 8 小时')
    lease.expires_at = expires_at
    lease.minutes += minutes
    lease.save(update_fields=['minutes', 'expires_at'])
    log(request.user, '续期', f'延长 {minutes} 分钟', asset)
    return Response({'expires_at': expires_at})


def finish(lease, actor):
    # Keep the row and block all new sessions until KoKo confirms disconnect.
    if sessions.disconnect_holder(lease, actor):
        lease.delete()
        return True
    if lease.status != 'releasing':
        lease.status = 'releasing'
        lease.save(update_fields=['status'])
    return False


@endpoint('POST')
@transaction.atomic
def release(request, lease_id):
    asset, lease = locked_record(Lease, lease_id)
    owner = lease.user_id == request.user.pk
    if not owner and not is_admin(request.user):
        fail(403, '只能释放自己的服务器')
    if lease.status == 'busy':
        action = '主动释放' if owner else '强制释放'
        if lease.expires_at <= timezone.now():
            action = '到期释放'
        log(request.user, action, f'{lease.user.name} · {lease.purpose}', asset)
    return Response({'ok': True, 'pending': not finish(lease, request.user)})


@transaction.atomic
def reconcile(asset_id):
    asset = lock_asset(asset_id)
    lease = Lease.objects.select_related('user').filter(asset=asset).first()
    if lease:
        if lease.status == 'busy':
            if lease.expires_at > timezone.now() and lease.user.is_valid and asset.is_active:
                return
            action = '到期释放' if lease.expires_at <= timezone.now() else '停用释放'
            log(lease.user, action, lease.purpose, asset)
        finish(lease, lease.user)
        # Commit the release independently. A failed probe for the next waiter
        # must never roll back this task or revive an expired lease.
        return

    first = QueueEntry.objects.filter(asset=asset).select_related('user').order_by('created_at', 'id').first()
    if not first:
        return
    if not first.user.is_valid:
        log(first.user, '取消排队', '账号已停用或过期', asset)
        first.delete()
        return
    if sessions.live(asset_id).exclude(user_id=str(first.user_id)).exists():
        return
    pool = PoolAsset.objects.filter(asset=asset).first()
    if not pool or health_data(pool)['host'] != 'online':
        return
    require_online(asset)
    try:
        require_access(asset, first.user)
    except HubError:
        log(first.user, '取消排队', '服务器授权已失效', asset)
        first.delete()
        return
    log(first.user, '自动分配', f'排队轮到，预计使用 {first.minutes} 分钟', asset)
    reserve(asset, first.user, first.minutes, first.purpose)
    first.delete()


def tick():
    """Run from the Core worker in the default organization, safe across restarts."""
    now = timezone.now()
    ending = Lease.objects.filter(
        ~Q(status='busy') | Q(expires_at__lte=now) | Q(user__is_active=False)
        | Q(user__date_expired__lte=now) | Q(asset__is_active=False)
    ).values_list('asset_id', flat=True)
    waiting = QueueEntry.objects.exclude(
        asset_id__in=Lease.objects.values('asset_id')
    ).values_list('asset_id', flat=True)
    for asset_id in sorted(set(ending) | set(waiting)):
        try:
            reconcile(asset_id)
        except Exception:
            logger.exception('交接服务器失败，将自动重试，资产 %s', asset_id)


def snapshot(assets, user):
    """Batch the display reads. Mutating requests always recheck under the asset lock."""
    ids = [asset.pk for asset in assets]
    leases = {lease.asset_id: lease for lease in
              Lease.objects.filter(asset_id__in=ids).select_related('user')}
    waiting = defaultdict(list)
    entries = QueueEntry.objects.filter(asset_id__in=ids).select_related('user').order_by('created_at', 'id')
    for entry in entries:
        waiting[entry.asset_id].append({
            'id': str(entry.pk), 'user_id': str(entry.user_id),
            'user_name': entry.user.name, 'minutes': entry.minutes,
        })

    now = timezone.now()
    active = sessions.describe_many(ids, user)
    result = {}
    for pk in ids:
        rows = active[str(pk)]
        queue = waiting[pk]
        lease = leases.get(pk)
        holder = None
        status = 'waiting' if queue else 'shared' if rows else 'free'
        if lease:
            status = 'releasing' if lease.expires_at <= now else lease.status
            holder = {
                'id': str(lease.pk), 'user_id': str(lease.user_id), 'user_name': lease.user.name,
                'purpose': lease.purpose, 'started_at': lease.started_at,
                'expires_at': lease.expires_at,
                'can_extend': status == 'busy' and lease.user_id == user.pk and not queue and
                lease.expires_at - lease.started_at <= timedelta(minutes=MAX_MINUTES - MIN_MINUTES),
            }
        result[str(pk)] = {
            'status': status, 'lease': holder, 'queue': queue,
            'sessions': rows, 'sessions_known': True,
            'unexpected_sessions': status == 'busy' and any(
                row['user_id'] != str(lease.user_id) for row in rows
            ),
        }
    return result


urlpatterns = [
    path('assets/<uuid:asset_id>/sessions', asset_sessions),
    path('assets/<uuid:asset_id>/claim', claim),
    path('assets/<uuid:asset_id>/queue', enqueue),
    path('queue/<uuid:entry_id>', cancel),
    path('leases/<uuid:lease_id>/extend', extend),
    path('leases/<uuid:lease_id>/release', release),
]
