"""Pool grouping is for presentation only. It never changes asset permissions."""
import re
from uuid import UUID

from django.db import connection, transaction
from django.urls import path
from rest_framework.response import Response

from .common import endpoint, fail, log
from .models import PoolAsset, PoolGroup


DEFAULT_GROUP = '默认分组'


def lock_inventory():
    # Include empty tables: two admins could be adding the first group or host.
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(3280446)')


def as_uuid(value):
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            pass
    fail(422, '服务器或分组编号不正确，请重新选择')


def require_group(group_id):
    if group_id is None:
        return None
    group = PoolGroup.objects.filter(pk=as_uuid(group_id)).first()
    if not group:
        fail(404, '分组已不存在，请重新选择')
    return group


def valid_name(body, current_id=None):
    value = body.get('name') if isinstance(body, dict) else None
    if not isinstance(value, str) or not re.fullmatch(r'[^\x00-\x1f\x7f]{1,48}', value):
        fail(422, '请填写 1 至 48 个字符的分组名称')
    name = value.strip()
    if not name or name.casefold() in (DEFAULT_GROUP, '/default'):
        fail(422, '请填写自定义分组名称，不能使用默认分组名称')
    existing = PoolGroup.objects.exclude(pk=current_id).values_list('name', flat=True)
    if any(other.casefold() == name.casefold() for other in existing):
        fail(409, '分组名称已存在')
    return name


@endpoint('POST', admin=True)
@transaction.atomic
def create(request):
    lock_inventory()
    group = PoolGroup.objects.create(name=valid_name(request.data))
    log(request.user, '新建分组', group.name)
    return Response({'id': group.pk, 'name': group.name}, status=201)


@endpoint('PATCH', 'DELETE', admin=True)
@transaction.atomic
def change(request, group_id):
    lock_inventory()
    group = require_group(str(group_id))
    if request.method == 'DELETE':
        log(request.user, '删除分组', f'{group.name} · 组内服务器转入{DEFAULT_GROUP}')
        group.delete()  # PoolAsset.group uses SET_NULL.
        return Response({'ok': True})
    name = valid_name(request.data, group.pk)
    if name != group.name:
        log(request.user, '重命名分组', f'{group.name} → {name}')
        group.name = name
        group.save(update_fields=['name'])
    return Response({'id': group.pk, 'name': group.name})


@endpoint('POST', admin=True)
@transaction.atomic
def assign(request):
    data = request.data
    if not isinstance(data, dict) or 'group_id' not in data:
        fail(422, '请选择目标分组')
    items = data.get('asset_ids')
    if not isinstance(items, list) or not items:
        fail(422, '请至少选择一台服务器')
    ids = {as_uuid(key) for key in items}
    lock_inventory()
    target = require_group(data['group_id'])
    assets = list(PoolAsset.objects.filter(asset_id__in=ids).order_by('asset_id')
                  .select_related('group', 'asset').select_for_update(of=('self',)))
    if len(assets) != len(ids):
        fail(409, '部分服务器已移出服务器池，请重新选择。本次未修改任何服务器')
    target_id = target.pk if target else None
    changes = [row for row in assets if row.group_id != target_id]
    for row in changes:
        previous = row.group.name if row.group_id else DEFAULT_GROUP
        log(request.user, '调整分组', f'{previous} → {target.name if target else DEFAULT_GROUP}', row.asset)
    if changes:
        PoolAsset.objects.filter(asset_id__in=[a.asset_id for a in changes]).update(group_id=target_id)
    return Response({'changed': len(changes)})


urlpatterns = [
    path('groups', create),
    path('groups/assign', assign),
    path('groups/<uuid:group_id>', change),
]
