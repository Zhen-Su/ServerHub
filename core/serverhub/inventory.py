"""Admin-managed SSH pool. Managed credentials stay in the native account vault."""
import ipaddress
import re
from functools import partial

from django.db import transaction
from django.db.models import Count, Q
from django.urls import path
from django.views.decorators.debug import sensitive_variables
from rest_framework.response import Response

from accounts.models import Account
from assets.models import Asset, Host, Platform, Protocol
from terminal.models import Session

from .common import endpoint, fail, grant, lock_asset, log
from .groups import as_uuid, lock_inventory, require_group
from .health import allowed_ip, refresh, ssh_port
from .models import Lease, PoolAsset, QueueEntry


def address_value(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 253 or '%' in value:
        fail(422, '请填写有效的 IP 地址或主机名')
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        label = r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?'
        if (not all(re.fullmatch(label, part) for part in value.split('.'))
                or value.lower().split('.')[-1] == 'localhost'
                or re.fullmatch(r'[0-9.]+', value)):
            fail(422, '请填写有效的 IP 地址或主机名')
        return value.lower()
    if not allowed_ip(ip):
        fail(422, '请填写可从 SSH 网关访问的服务器地址')
    return str(ip)


def candidates():
    roots = (Account.objects.filter(username='root', is_active=True)
             .values('asset_id').annotate(total=Count('pk'), named=Count('pk', filter=Q(name='root')))
             .filter(total=1, named=1).values('asset_id'))
    hosts = (Host.objects.filter(is_active=True, zone__isnull=True, pk__in=roots)
             .exclude(pk__in=PoolAsset.objects.values('asset_id'))
             .select_related('platform').prefetch_related('protocols').order_by('name'))
    return [{'id': host.pk, 'name': host.name, 'ip': host.address, 'os': host.platform.name}
            for host in hosts if ssh_port(host)]


@sensitive_variables('body', 'password')
def create_host(body):
    name = body.get('name')
    if (not isinstance(name, str) or name != name.strip()
            or not re.fullmatch(r'[^\x00-\x1f\x7f/\\]{1,100}', name)):
        fail(422, '请输入有效的服务器名称，不能含斜杠或首尾空白')
    address = address_value(body.get('address'))
    port = body.get('port', 22)
    if type(port) is not int or not 1 <= port <= 65535:
        fail(422, 'SSH 端口应为 1 到 65535 的整数')
    password = body.get('password')
    if not isinstance(password, str) or not 1 <= len(password) <= 1024 or '\0' in password:
        fail(422, '请输入有效的托管账号密码')
    if Asset.objects.filter(Q(name__iexact=name) | Q(address__iexact=address)).exists():
        fail(409, '该名称或地址已存在，请选择导入已有服务器')
    platform = Platform.objects.filter(name='Linux').first()
    if not platform:
        fail(409, '未找到 Linux 平台，请检查平台配置')
    host = Host.objects.create(name=name, address=address, platform=platform)
    if host.zone_id:
        fail(409, '目前仅支持 SSH 网关可直连的服务器')
    Protocol.objects.update_or_create(asset_id=host.pk, name='ssh', defaults={'port': port})
    account = Account(asset=host, name='root', username='root', privileged=True, secret_type='password')
    account.secret = password
    account.save()
    return host


def import_host(asset_id):
    host = lock_asset(asset_id)
    if (not host.is_active or host.zone_id or not Host.objects.filter(pk=asset_id).exists()
            or not ssh_port(host)):
        fail(409, '请选择已启用且 SSH 网关可直连的主机')
    address_value(host.address)
    accounts = list(Account.objects.select_for_update().filter(
        asset_id=asset_id, username='root', is_active=True)[:2])
    if len(accounts) != 1 or accounts[0].name != 'root' or not accounts[0].has_secret:
        fail(409, '服务器需要一个有效的托管 root 账号，请检查账号配置')
    if PoolAsset.objects.filter(
        Q(asset_id=asset_id) | Q(asset__address__iexact=host.address) | Q(asset__name__iexact=host.name)
    ).exists():
        fail(409, '该服务器、名称或地址已在服务器池中')
    return host


@endpoint('GET', 'POST', admin=True)
@sensitive_variables('body')
def inventory(request):
    if request.method == 'GET':
        return Response(candidates())
    body = request.data
    if not isinstance(body, dict):
        fail(422, '请填写完整的服务器信息')
    create = 'asset_id' not in body
    with transaction.atomic():
        lock_inventory()
        group = require_group(body.get('group_id'))
        asset = create_host(body) if create else import_host(as_uuid(body['asset_id']))
        PoolAsset.objects.create(asset=asset, group=group)
        grant().assets.add(asset)
        action = '新增' if create else '导入已有资产'
        log(request.user, '接入服务器', f'{action} · {group.name}' if group else action, asset)
        transaction.on_commit(partial(refresh, asset.pk), robust=True)
    return Response({'id': asset.pk, 'name': asset.name}, status=201)


@endpoint('DELETE', admin=True)
@transaction.atomic
def remove(request, asset_id):
    lock_inventory()
    asset = lock_asset(asset_id)
    pool = PoolAsset.objects.filter(asset_id=asset_id)
    if not pool.exists():
        fail(404, '服务器已移出资源池')
    if (Lease.objects.filter(asset_id=asset_id).exists()
            or QueueEntry.objects.filter(asset_id=asset_id).exists()):
        fail(409, '服务器仍有占用或排队，请先完成交接')
    if Session.objects.filter(asset_id=str(asset_id), is_finished=False).exists():
        fail(409, '服务器仍有在线人员，请先完成交接')
    grant().assets.remove(asset)
    pool.delete()
    log(request.user, '移出服务器', '保留资产及托管账号', asset)
    return Response({'ok': True})


@endpoint('POST', admin=True)
def sync(request):
    # PoolAsset points to the live asset. Only the grant and reachability need refreshing.
    with transaction.atomic():
        lock_inventory()
        ids = list(PoolAsset.objects.values_list('asset_id', flat=True))
        grant().assets.set(ids)
        log(request.user, '同步资产', f'已同步 {len(ids)} 台服务器')
    refresh()
    return Response({'count': len(ids)})


urlpatterns = [
    path('inventory', inventory),
    path('inventory/<uuid:asset_id>', remove),
    path('sync', sync),
]
