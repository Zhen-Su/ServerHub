import asyncio
import logging
from rest_framework.renderers import JSONRenderer
import os
import re
from asgiref.sync import sync_to_async
from django.core.cache import cache
from django.db import transaction
from django.http import StreamingHttpResponse
from django.urls import path
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
import requests
from . import leases, health, policy
from .common import endpoint, is_admin, require_access, lock_asset, log, fail, session_user
from .models import AccessDenial, Event, PoolGroup, PoolAsset
from .sso import authorize_terminal, flags, ssh_address


def options(asset, user):
    host = '127.0.0.1'
    port = int(os.environ.get('SERVERHUB_SSH_PORT', 2223))
    if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]*', user.username):
        fail(422, '用户名不支持客户端连接')
    sso = hasattr(user, 'ssoidentity')
    if sso:
        host, port = ssh_address()
    login = f'{user.username}#ssh#root#{asset.pk}'
    return {'ssh_command': f'ssh -p {port} -l "{login}" {host}',
            'ssh_client': {'host': host, 'port': port, 'username': login, 'sso': sso}}


@endpoint('GET')
def dashboard(request):
    user = request.user
    admin = is_admin(user)
    rows = list(PoolAsset.objects.select_related('asset__platform', 'group')
                .prefetch_related('asset__protocols').order_by('-created_at'))
    denied = set(AccessDenial.objects.filter(user=user).values_list('asset_id', flat=True))
    rows = [row for row in rows if row.asset_id not in denied]
    current = leases.snapshot([r.asset for r in rows], user)
    assets = []
    for row in rows:
        asset = row.asset
        state = current[str(asset.pk)]
        probe = health.health_data(row)
        owns = state['status'] == 'busy' and state['lease']['user_id'] == str(user.pk)
        if owns and probe['host'] == 'online':
            state.update(options(asset, user))
        assets.append(dict(
            id=asset.pk, name=asset.name, ip=asset.address, os=asset.platform.name,
            group_id=row.group_id, group=row.group.name if row.group_id else '默认分组',
            health=probe, removable=admin and not state['sessions'] and not state['queue']
            and not state['lease'], **state))
    now = timezone.now()
    return Response(dict(**flags(), user_id=user.pk, now=now, sessions_at=now, assets=assets, manage_assets=admin,
                         groups=list(PoolGroup.objects.order_by('name').values('id', 'name')),
                         terminal_enabled=True, ssh_account='root'))


@endpoint('GET')
def history(request):
    rows = Event.objects.all()
    if not is_admin(request.user):
        denied = AccessDenial.objects.filter(user=request.user).values_list('asset__name', flat=True)
        rows = rows.exclude(asset_name='系统').exclude(asset_name__in=denied)
    return Response(list(rows.order_by('-at', 'id').values()[:500]))


@transaction.atomic
def checked_target(asset_id, user, action):
    asset = lock_asset(asset_id)
    account = require_access(asset, user)
    health.require_online(asset)
    try:
        policy.check_access(asset, user, 'connect')
    except PermissionDenied as exc:
        fail(409, str(exc.detail))
    log(user, action, 'SSH', asset)
    return asset, account


@endpoint('POST')
def connect(request, asset_id):
    asset, _ = checked_target(asset_id, request.user, '查看连接信息')
    return Response(options(asset, request.user))


# Core enables ATOMIC_REQUESTS. Commit checked_target's asset lock before
# making the token request, whose foreign key needs that same asset row.
@transaction.non_atomic_requests
@endpoint('POST')
def terminal(request, asset_id):
    # The browser receives only the connection ID and KoKo's one-use ticket.
    # Core rechecks the reservation when issuing, consuming and creating a session.
    if request.session.get('hub_sso_until'):
        challenge = authorize_terminal(request, asset_id)
        if challenge is not None:
            return challenge
    asset, account = checked_target(asset_id, request.user, '请求网页终端')
    with requests.Session() as client:
        client.trust_env = False
        client.headers.update({'Authorization': 'Bearer ' + request.session['hub_bearer'],
                               'X-JMS-ORG': str(asset.org_id)})
        try:
            resp = client.post('http://127.0.0.1/api/v1/authentication/connection-token/?acl_stepwise=true',
                               json=dict(asset=str(asset.pk), account=str(account.pk), protocol='ssh',
                                         connect_method='web_cli', connect_options={}), timeout=10)
            if resp.status_code != 201:
                fail(403, '网页终端连接未获授权，请检查当前使用状态')
            token_id = resp.json()['id']
            resp = client.post('http://127.0.0.1/koko/api/connect-ticket/',
                               json={'token_id': token_id}, timeout=10)
            resp.raise_for_status()
            return Response({'token_id': token_id, 'ticket': resp.json()['ticket']})
        except (requests.RequestException, KeyError, ValueError) as exc:
            logging.getLogger(__name__).warning('Terminal handshake failed: %s stage=%s', type(exc).__name__, 'ticket' if 'token_id' in locals() else 'issue')
            fail(502, '网页终端暂时无法连接，请稍后重试')


@endpoint('GET')
def events(request):
    # Gunicorn serves Core through ASGI. An async iterator frees the worker
    # during idle periods. Bound each stream even when a proxy loses its client.
    async def stream():
        previous = None
        for second in range(90):
            if second % 10 == 0 and not await sync_to_async(session_user)(request.session):
                yield 'event: expired\ndata: expired\n\n'
                return
            revision = await cache.aget('hub:revision')
            if revision != previous:
                yield 'data: refresh\n\n'
                previous = revision
            elif second % 10 == 0:
                yield 'data: heartbeat\n\n'
            await asyncio.sleep(1)
    response = StreamingHttpResponse(stream(), content_type='text/event-stream')
    response['X-Accel-Buffering'] = 'no'
    return response


class StreamRenderer(JSONRenderer):
    media_type = 'text/event-stream'
    format = 'event-stream'


events.cls.renderer_classes = [JSONRenderer, StreamRenderer]


urlpatterns = [
    path('dashboard', dashboard), path('history', history), path('events', events),
    path('assets/<uuid:asset_id>/connect', connect),
    path('assets/<uuid:asset_id>/terminal', terminal),
]
