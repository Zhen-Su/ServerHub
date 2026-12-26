"""One browser approval per SSH transport and target. No password crosses the browser."""
import secrets
from datetime import datetime, timedelta, timezone as dt_timezone
from uuid import UUID

import requests
from django.db import transaction
from django.urls import path
from django.utils import timezone
from rest_framework.response import Response
from users.models import User

from . import sso
from .board import checked_target
from .common import endpoint, fail, log, require_access
from .models import Member, PoolAsset, SSHApproval, SSOIdentity


def create_challenge(username, target, source_ip):
    if not sso.enabled() or not sso.EMPLOYEE.fullmatch(username):
        raise PermissionError
    try:
        lookup = {'asset_id': UUID(target)}
    except ValueError:
        lookup = {'asset__name': target}
    server = PoolAsset.objects.get(asset__is_active=True, **lookup)
    code = ''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(8))
    row = SSHApproval.objects.create(username=username, target=server, source_ip=source_ip, code=code,
                                     expires_at=timezone.now() + timedelta(seconds=120))
    return str(row.pk), code, sso.SITE + '/ssh?code=' + code


@endpoint('GET', 'POST')
@transaction.atomic
def approval(request):
    data = request.data if request.method == 'POST' else request.GET
    code = sso.pairing_code(data.get('code'))
    bound = request.session.get('hub_challenge')
    if not sso.enabled() or not bound or not request.session.get('hub_sso_until'):
        fail(401, '请通过 SSO 验证本次 SSH 登录')
    user = User.objects.select_for_update(no_key=True).get(pk=request.user.pk)
    row = SSHApproval.objects.select_for_update().filter(id=bound, code=code, username=user.username).first()
    if not row:
        fail(401, '请为这个授权码重新登录')
    if row.status != 'pending' or row.expires_at <= timezone.now():
        fail(410, '授权请求已处理或已过期')
    asset = row.target.asset
    if request.method == 'GET':
        require_access(asset, user)
    if request.method == 'POST':
        action = data.get('action')
        if action not in ('approve', 'deny'):
            fail(422, '请选择同意或拒绝')
        if action == 'approve':
            checked_target(asset.pk, user, '批准 SSH 登录')
            row.user = user
            row.version = request.session['hub_version']
            row.status = 'approved'
            row.expires_at = min(row.expires_at, datetime.fromtimestamp(
                request.session['hub_sso_until'], tz=dt_timezone.utc))
        else:
            row.status = 'denied'
            log(user, '拒绝 SSH 登录', row.source_ip, asset)
        row.save()
        request.session.pop('hub_challenge', None)
    return Response(dict(username=user.username, name=user.name, asset_name=asset.name,
                         ip=asset.address, source_ip=row.source_ip, code=code,
                         expires_at=row.expires_at, status=row.status))


def take_approval(challenge_id):
    # Delete atomically before issuing credentials. No reusable state is returned
    # to the browser or retained by the SSH frontend.
    with transaction.atomic():
        row = SSHApproval.objects.select_for_update().get(pk=challenge_id)
        if row.expires_at <= timezone.now() or row.status == 'denied':
            raise PermissionError
        if row.status == 'pending':
            return None
        if row.status != 'approved' or not row.user_id:
            raise PermissionError
        row.delete()
    member = Member.objects.select_related('user').get(user_id=row.user_id, session_version=row.version)
    if not SSOIdentity.objects.filter(user=member.user, issuer=sso.ISSUER).exists():
        raise PermissionError
    asset, account = checked_target(row.target_id, member.user, 'SSO 连接服务器')
    if row.expires_at <= timezone.now():
        raise PermissionError
    token, _ = member.user.create_bearer_token(age=30)
    with requests.Session() as client:
        client.trust_env = False
        response = client.post(
            'http://127.0.0.1/api/v1/authentication/connection-token/?acl_stepwise=true',
            headers={'Authorization': 'Bearer ' + token, 'X-JMS-ORG': str(asset.org_id)},
            json=dict(asset=str(asset.pk), account=str(account.pk), protocol='ssh',
                      connect_method='ssh_client', connect_options={}), timeout=8, allow_redirects=False)
        if response.status_code != 201:
            raise PermissionError
        ticket = response.json()
        if not ticket.get('value') or row.expires_at <= timezone.now():
            raise PermissionError
        return ticket['id'], ticket['value']


def cancel_challenge(challenge_id):
    SSHApproval.objects.filter(pk=challenge_id).delete()


urlpatterns = [path('ssh/approval', approval)]
